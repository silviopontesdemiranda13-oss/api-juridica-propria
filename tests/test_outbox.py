"""Contrato offline da outbox, com entregadores e transportes injetados."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import pytest

from api_juridica.cnj import validar
from api_juridica.fontes.base import RespostaTransporte
from api_juridica.modelos import Evento
from api_juridica.outbox import EntregaResultado, EntregadorWebhook, ResumoOutbox, processar
from api_juridica.store import Banco
from api_juridica.webhooks import verificar
from uteis import cnj_sintetico

MOMENTO = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
DESTINO = "https://webhook.invalid/ficticio"
CHAVE = "chave_ficticia_apenas_para_testes"


def agora_fixo() -> datetime:
    """Fornece um instante UTC determinístico."""
    return MOMENTO


def evento(seq: int = 1) -> Evento:
    """Cria um evento sem identificadores de processos reais."""
    return Evento.criar(
        "alteracao_ficticia", validar(cnj_sintetico(seq=seq)).normalizado,
        {"nota": "ação fictícia"}, MOMENTO,
    )


class EntregadorFixo:
    """Registra chamadas e devolve resultado sem efeitos de rede."""

    def __init__(self, resultado: EntregaResultado) -> None:
        """Guarda o resultado e inicia o histórico de entregas."""
        self.resultado = resultado
        self.recebidos: list[Evento] = []

    def __call__(self, recebido: Evento) -> EntregaResultado:
        """Registra o evento que seria entregue."""
        self.recebidos.append(recebido)
        return self.resultado


class TransporteFalso:
    """Captura somente requisições em memória."""

    def __init__(self, status: int = 204, erro: Exception | None = None) -> None:
        """Configura a resposta fictícia sem inicializar clientes de rede."""
        self.status = status
        self.erro = erro
        self.chamadas: list[dict[str, Any]] = []

    def requisitar(
        self, metodo: str, url: str, *,
        cabecalhos: dict[str, str] | None = None, corpo: bytes | None = None,
    ) -> RespostaTransporte:
        """Não abre sockets, nem mesmo quando o destino é válido."""
        self.chamadas.append({"metodo": metodo, "url": url, "cabecalhos": cabecalhos, "corpo": corpo})
        if self.erro is not None:
            raise self.erro
        return RespostaTransporte(self.status, b"")


@pytest.fixture
def banco(tmp_path: Path) -> Iterator[Banco]:
    """Fecha a conexão temporária em sucesso e em falha."""
    instancia = Banco(tmp_path / "outbox.sqlite3")
    try:
        yield instancia
    finally:
        instancia.fechar()


def test_sucesso_marca_entregue_e_registra_historico(banco: Banco) -> None:
    """A marca de entrega e seu histórico não removem o evento."""
    original = evento()
    banco.eventos.enfileirar(original)
    entregador = EntregadorFixo(EntregaResultado(True, 204))
    assert processar(banco, entregador, agora=agora_fixo) == ResumoOutbox(1, 1, 0, 0)
    assert entregador.recebidos == [original]
    assert banco.eventos.pendentes() == []
    assert banco.eventos.obter(original.id) == original
    registro = banco.entregas.historico(original.id)[0]
    assert registro["sucesso"] is True
    assert registro["status_http"] == 204
    assert registro["tentativa"] == 1
    assert registro["em"] == MOMENTO
    assert registro["destino_url"] == ""
    entregue = banco._conexao.execute("SELECT entregue_em FROM eventos_outbox WHERE id = ?", (original.id,)).fetchone()[0]
    assert datetime.fromisoformat(entregue) == MOMENTO
    assert processar(banco, entregador, agora=agora_fixo) == ResumoOutbox(0, 0, 0, 0)
    assert entregador.recebidos == [original]


def test_falha_incrementa_tentativas_sem_remover_da_fila(banco: Banco) -> None:
    """Falha explícita mantém evento, diagnóstico e número da tentativa."""
    original = evento()
    banco.eventos.enfileirar(original)
    entregador = EntregadorFixo(EntregaResultado(False, 503, "HTTP 503 fictício"))
    assert processar(banco, entregador, agora=agora_fixo) == ResumoOutbox(1, 0, 1, 0)
    assert banco.eventos.pendentes() == [original]
    linha = banco._conexao.execute("SELECT * FROM eventos_outbox WHERE id = ?", (original.id,)).fetchone()
    assert linha["entregas_tentativas"] == 1
    assert linha["ultimo_erro"] == "HTTP 503 fictício"
    assert datetime.fromisoformat(linha["ultima_tentativa_em"]) == MOMENTO
    historico = banco.entregas.historico(original.id)
    assert len(historico) == 1
    assert historico[0]["sucesso"] is False
    assert historico[0]["detalhe"] == "HTTP 503 fictício"
    assert historico[0]["tentativa"] == 1


def test_falha_seguida_de_sucesso_preserva_duas_tentativas(banco: Banco) -> None:
    """A retentativa conserva a identidade original do evento."""
    original = evento()
    banco.eventos.enfileirar(original)
    falha = EntregadorFixo(EntregaResultado(False, 500, "HTTP 500 fictício"))
    sucesso = EntregadorFixo(EntregaResultado(True, 200))
    processar(banco, falha, agora=agora_fixo)
    assert processar(banco, sucesso, agora=agora_fixo) == ResumoOutbox(1, 1, 0, 0)
    assert falha.recebidos == sucesso.recebidos == [original]
    historico = banco.entregas.historico(original.id)
    assert [registro["tentativa"] for registro in historico] == [1, 2]
    assert [registro["sucesso"] for registro in historico] == [False, True]
    assert banco.eventos.pendentes() == []


def test_teto_retem_evento_sem_chamar_entregador(banco: Banco) -> None:
    """O teto é retenção explícita, não descarte nem falsa entrega."""
    original = evento()
    banco.eventos.enfileirar(original)
    entregador = EntregadorFixo(EntregaResultado(False, 500, "falha fictícia"))
    for _ in range(2):
        assert processar(banco, entregador, max_tentativas=2, agora=agora_fixo).falhos == 1
    assert processar(banco, entregador, max_tentativas=2, agora=agora_fixo) == ResumoOutbox(1, 0, 0, 1)
    assert entregador.recebidos == [original, original]
    assert banco.eventos.pendentes() == [original]
    assert len(banco.entregas.historico(original.id)) == 2


def test_excecao_do_entregador_vira_falha_registrada(banco: Banco, caplog: pytest.LogCaptureFixture) -> None:
    """Exceção inesperada não apaga o evento nem fica sem log."""
    original = evento()
    banco.eventos.enfileirar(original)

    def quebrado(recebido: Evento) -> EntregaResultado:
        """Simula uma implementação de entrega defeituosa."""
        raise RuntimeError("falha fictícia no entregador")

    assert processar(banco, quebrado, agora=agora_fixo) == ResumoOutbox(1, 0, 1, 0)
    assert banco.eventos.pendentes() == [original]
    assert banco.entregas.historico(original.id)[0]["detalhe"] == "exceção: RuntimeError"
    linha = banco._conexao.execute("SELECT entregas_tentativas, ultimo_erro FROM eventos_outbox WHERE id = ?", (original.id,)).fetchone()
    assert tuple(linha) == (1, "exceção: RuntimeError")
    assert any(registro.exc_info for registro in caplog.records)


def test_resultado_invalido_do_entregador_registra_falha_e_continua(
    banco: Banco, caplog: pytest.LogCaptureFixture,
) -> None:
    """Um contrato de entrega quebrado não interrompe os demais eventos."""
    primeiro, segundo = evento(1), evento(2)
    banco.eventos.enfileirar(primeiro)
    banco.eventos.enfileirar(segundo)

    def entregar(recebido: Evento) -> EntregaResultado:
        """Viola deliberadamente o contrato somente para o primeiro evento."""
        if recebido.id == primeiro.id:
            return cast(EntregaResultado, None)
        return EntregaResultado(True, 204)

    assert processar(banco, entregar, agora=agora_fixo) == ResumoOutbox(2, 1, 1, 0)
    assert banco.eventos.pendentes() == [primeiro]
    assert banco.entregas.historico(primeiro.id)[0]["detalhe"] == "exceção: TypeError"
    assert any(registro.exc_info for registro in caplog.records)


def test_rodada_mista_contabiliza_todos_os_estados(banco: Banco) -> None:
    """Cada evento selecionado pertence a exatamente um estado do resumo."""
    sucesso, falha, retido = evento(1), evento(2), evento(3)
    for original in (sucesso, falha, retido):
        banco.eventos.enfileirar(original)
    banco.eventos.registrar_falha(retido.id, "teto fictício", MOMENTO)
    recebidos: list[str] = []

    def entregar(recebido: Evento) -> EntregaResultado:
        """Usa somente a identidade sintética para escolher o resultado."""
        recebidos.append(recebido.id)
        return EntregaResultado(recebido.id == sucesso.id, 200 if recebido.id == sucesso.id else 500, "resposta fictícia")

    resumo = processar(banco, entregar, max_tentativas=1, agora=agora_fixo)
    assert resumo == ResumoOutbox(3, 1, 1, 1)
    assert resumo.enfileirados == resumo.entregues + resumo.falhos + resumo.retidos
    assert recebidos == [sucesso.id, falha.id]
    assert banco.eventos.pendentes() == [falha, retido]


def test_limite_restringe_a_rodada_sem_perder_eventos(banco: Banco) -> None:
    """A contagem de enfileirados representa o lote selecionado."""
    primeiro, segundo = evento(1), evento(2)
    banco.eventos.enfileirar(primeiro)
    banco.eventos.enfileirar(segundo)
    entregador = EntregadorFixo(EntregaResultado(True, 200))
    assert processar(banco, entregador, limite=0, agora=agora_fixo) == ResumoOutbox(0, 0, 0, 0)
    assert entregador.recebidos == []
    assert processar(banco, entregador, limite=1, agora=agora_fixo) == ResumoOutbox(1, 1, 0, 0)
    assert entregador.recebidos == [primeiro]
    assert banco.eventos.pendentes() == [segundo]


def test_falha_sem_detalhe_ainda_tem_diagnostico(banco: Banco) -> None:
    """Um resultado negativo sem mensagem não vira erro vazio."""
    original = evento()
    banco.eventos.enfileirar(original)
    processar(banco, EntregadorFixo(EntregaResultado(False)), agora=agora_fixo)
    detalhe = banco.entregas.historico(original.id)[0]["detalhe"]
    assert isinstance(detalhe, str) and detalhe
    assert banco.eventos.pendentes() == [original]


@pytest.mark.parametrize("limite,max_tentativas", [(-1, 5), (50, 0), (50, -1)])
def test_configuracao_invalida_e_explicita(banco: Banco, limite: int, max_tentativas: int) -> None:
    """Não confunde limites inválidos com uma rodada vazia."""
    with pytest.raises(ValueError):
        processar(banco, EntregadorFixo(EntregaResultado(True)), limite, max_tentativas, agora=agora_fixo)


@pytest.mark.parametrize("sucesso", [True, False])
def test_falha_do_historico_desfaz_marca_e_permite_reentrega(
    banco: Banco, monkeypatch: pytest.MonkeyPatch, sucesso: bool,
) -> None:
    """Entrega ao menos uma vez exige commit atômico do controle local."""
    original = evento()
    banco.eventos.enfileirar(original)
    entregador = EntregadorFixo(EntregaResultado(sucesso, 204 if sucesso else 500, "resposta fictícia"))
    registrar = banco.entregas.registrar

    def falhar_historico(
        evento_id: str, destino_url: str, status_http: int | None, sucesso: bool,
        tentativa: int, detalhe: str | None, em: datetime | None = None,
    ) -> None:
        """Falha sem simular uma confirmação de persistência."""
        raise sqlite3.OperationalError("falha fictícia no histórico")

    monkeypatch.setattr(banco.entregas, "registrar", falhar_historico)
    with pytest.raises(sqlite3.OperationalError, match="histórico"):
        processar(banco, entregador, agora=agora_fixo)
    assert banco.eventos.pendentes() == [original]
    assert banco.entregas.historico(original.id) == []
    linha = banco._conexao.execute("SELECT entregas_tentativas, ultimo_erro FROM eventos_outbox WHERE id = ?", (original.id,)).fetchone()
    assert tuple(linha) == (0, None)
    monkeypatch.setattr(banco.entregas, "registrar", registrar)
    entregador.resultado = EntregaResultado(True, 204)
    assert processar(banco, entregador, agora=agora_fixo).entregues == 1
    assert entregador.recebidos == [original, original]


def test_webhook_sem_destino_tem_falha_explicita() -> None:
    """Ausência de rota nunca é interpretada como envio concluído."""
    transporte = TransporteFalso()
    entregador = EntregadorWebhook(transporte, {}, CHAVE, agora=agora_fixo)
    assert entregador(evento()) == EntregaResultado(False, None, "sem destino configurado para o tipo de evento")
    assert transporte.chamadas == []


def test_webhook_sem_transporte_fica_offline() -> None:
    """Só uma injeção explícita pode executar a requisição."""
    entregador = EntregadorWebhook(None, {"alteracao_ficticia": DESTINO}, CHAVE, agora=agora_fixo)
    assert entregador(evento()) == EntregaResultado(False, None, "transporte não configurado (modo offline)")


@pytest.mark.parametrize("status", [200, 201, 204, 299, 199, 300, 500])
def test_webhook_sucesso_apenas_para_2xx(status: int) -> None:
    """Redirecionamento e erro HTTP permanecem falhas explícitas."""
    transporte = TransporteFalso(status)
    resultado = EntregadorWebhook(transporte, {"alteracao_ficticia": DESTINO}, CHAVE, agora=agora_fixo)(evento())
    assert resultado.sucesso is (200 <= status <= 299)
    assert resultado.status_http == status
    if not resultado.sucesso:
        assert resultado.detalhe is not None
        assert str(status) in resultado.detalhe
    assert len(transporte.chamadas) == 1


def test_webhook_envia_bytes_e_assinatura_com_relogio_injetado() -> None:
    """Assinatura cobre os bytes efetivos e a identidade original do evento."""
    original = evento()
    transporte = TransporteFalso()
    entregador = EntregadorWebhook(transporte, {original.tipo: DESTINO}, CHAVE.encode(), agora=agora_fixo)
    assert entregador(original).sucesso
    chamada = transporte.chamadas[0]
    assert chamada["metodo"] == "POST"
    assert chamada["url"] == DESTINO
    assert isinstance(chamada["corpo"], bytes)
    assert json.loads(chamada["corpo"])["id"] == original.id
    assert chamada["cabecalhos"]["X-Api-Juridica-Evento-Id"] == original.id
    assert verificar(
        CHAVE, chamada["corpo"], chamada["cabecalhos"]["X-Api-Juridica-Assinatura"],
        agora=int(MOMENTO.timestamp()),
    ) == (True, "ok")


@pytest.mark.parametrize("destino", ["http://webhook.invalid/ficticio", "https://localhost/ficticio", "https://127.0.0.1/ficticio"])
def test_webhook_destino_invalido_nao_chama_transporte(destino: str, caplog: pytest.LogCaptureFixture) -> None:
    """A validação de destino ocorre antes de qualquer transporte injetado."""
    transporte = TransporteFalso()
    entregador = EntregadorWebhook(transporte, {"alteracao_ficticia": destino}, CHAVE, agora=agora_fixo)
    resultado = entregador(evento())
    assert resultado.sucesso is False
    assert resultado.status_http is None
    assert resultado.detalhe
    assert transporte.chamadas == []
    assert caplog.records


def test_webhook_excecao_de_transporte_tem_motivo_e_log(caplog: pytest.LogCaptureFixture) -> None:
    """Falha de transporte não equivale a resposta HTTP vazia."""
    transporte = TransporteFalso(erro=TimeoutError("tempo fictício esgotado"))
    entregador = EntregadorWebhook(transporte, {"alteracao_ficticia": DESTINO}, CHAVE, agora=agora_fixo)
    resultado = entregador(evento())
    assert resultado.sucesso is False
    assert resultado.status_http is None
    assert resultado.detalhe is not None
    assert "TimeoutError" in resultado.detalhe
    assert "tempo fictício esgotado" in resultado.detalhe
    assert any(registro.exc_info for registro in caplog.records)


def test_processar_webhook_registra_destino_realmente_configurado(banco: Banco) -> None:
    """O histórico não inventa URL quando a entrega oferece o destino."""
    original = evento()
    banco.eventos.enfileirar(original)
    transporte = TransporteFalso()
    entregador = EntregadorWebhook(transporte, {original.tipo: DESTINO}, CHAVE, agora=agora_fixo)
    assert processar(banco, entregador, agora=agora_fixo) == ResumoOutbox(1, 1, 0, 0)
    assert banco.entregas.historico(original.id)[0]["destino_url"] == DESTINO
    assert len(transporte.chamadas) == 1


def test_processar_webhook_offline_nao_confirma_entrega(banco: Banco) -> None:
    """Modo offline retém a falha auditável no armazenamento."""
    original = evento()
    banco.eventos.enfileirar(original)
    entregador = EntregadorWebhook(None, {original.tipo: DESTINO}, CHAVE, agora=agora_fixo)
    assert processar(banco, entregador, agora=agora_fixo) == ResumoOutbox(1, 0, 1, 0)
    assert banco.eventos.pendentes() == [original]
    assert "offline" in banco.entregas.historico(original.id)[0]["detalhe"]


def test_relogio_ingenuo_nao_executa_entrega(banco: Banco) -> None:
    """Timestamp sem timezone é recusado antes de chamar o entregador."""
    banco.eventos.enfileirar(evento())
    entregador = EntregadorFixo(EntregaResultado(True))

    def agora_ingenuo() -> datetime:
        """Representa uma configuração de relógio inválida."""
        return MOMENTO.replace(tzinfo=None)

    with pytest.raises(ValueError, match="timezone"):
        processar(banco, entregador, agora=agora_ingenuo)
    assert entregador.recebidos == []


def test_tolerancia_negativa_e_rejeitada() -> None:
    """Configuração inválida não produz uma assinatura enganosa."""
    with pytest.raises(ValueError):
        EntregadorWebhook(None, {}, CHAVE, tolerancia_segundos=-1)


def test_resultados_e_resumos_sao_imutaveis() -> None:
    """Resultados de entrega e seus contadores não mudam após retorno."""
    resultado = EntregaResultado(True)
    resumo = ResumoOutbox(1, 1, 0, 0)
    with pytest.raises(FrozenInstanceError):
        setattr(resultado, "sucesso", False)
    with pytest.raises(FrozenInstanceError):
        setattr(resumo, "entregues", 0)
