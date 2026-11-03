"""Regressões dos achados da revisão independente de segurança.

Cada teste reproduz um defeito relatado pelo revisor externo. Eles devem
FALHAR antes das correções e passar depois — nenhum achado pode voltar.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier

import pytest

from api_juridica.cnj import Cnj, CnjInvalido, digito_verificador_esperado, validar
from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.fontes.astrea import ler_exportacao_csv
from api_juridica.fontes.base import RespostaTransporte
from api_juridica.fontes.djen import AdaptadorDjen, FiltrosDjen
from api_juridica.jobs import FilaJobs
from api_juridica.modelos import Observacao, PedidoConsulta, Proveniencia, ResultadoFonte
from api_juridica.outbox import EntregaResultado, ResumoOutbox, processar
from api_juridica.store import Banco
from api_juridica.webhooks import validar_destino
from api_juridica.worker import rodar_um
from uteis import cnj_sintetico

MOMENTO = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)


# --------------------------------------------------------------------- fakes

class Relogio:
    def __init__(self, instante: datetime = MOMENTO) -> None:
        self.instante = instante

    def __call__(self) -> datetime:
        return self.instante

    def avancar(self, segundos: int) -> None:
        self.instante += timedelta(seconds=segundos)


class ExecutorFixo:
    def __init__(self, resultados: list[ResultadoFonte]) -> None:
        self.resultados = resultados

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        return self.resultados


class EntregadorFixo:
    def __init__(self, resultado: EntregaResultado) -> None:
        self.resultado = resultado
        self.recebidos: list = []

    def __call__(self, recebido) -> EntregaResultado:
        self.recebidos.append(recebido)
        return self.resultado


class TransporteJson:
    def __init__(self, corpo: bytes, status: int = 200) -> None:
        self.corpo = corpo
        self.status = status
        self.chamadas: list[dict] = []

    def requisitar(self, metodo: str, url: str, *, cabecalhos=None, corpo=None) -> RespostaTransporte:
        self.chamadas.append({"metodo": metodo, "url": url, "corpo": corpo})
        return RespostaTransporte(self.status, self.corpo)


def _pedido(seq: int = 1) -> PedidoConsulta:
    return PedidoConsulta("consulta_cnj", validar(cnj_sintetico(seq=seq)).normalizado, "revisor_ficticio", MOMENTO)


def _observacao(cnj_normalizado: str, *, criado_em: datetime = MOMENTO) -> Observacao:
    return Observacao.criar(
        cnj_normalizado, "capa", {"classe": "Ação fictícia"},
        Proveniencia("fonte_ficticia", MOMENTO, "revisao-1"), criado_em,
    )


def _evento(seq: int = 1):
    from api_juridica.modelos import Evento

    return Evento.criar("revisao_ficticia", validar(cnj_sintetico(seq=seq)).normalizado, {"nota": "x"}, MOMENTO)


@pytest.fixture
def banco(tmp_path: Path) -> Iterator[Banco]:
    instancia = Banco(tmp_path / "revisao.sqlite3")
    try:
        yield instancia
    finally:
        instancia.fechar()


# ------------------------------------------------------------ CNJ: só ASCII

def test_cnj_rejeita_digitos_unicode_no_sequencial() -> None:
    """Dígitos arábico-indianos não podem formar um CNJ válido (achado LOG-9)."""
    valido = cnj_sintetico(seq=7)
    token = "".join(chr(ord(digito) + 0x0630) for digito in valido[:7]) + valido[7:]
    with pytest.raises(CnjInvalido):
        validar(token)


def test_cnj_rejeita_vinte_digitos_unicode() -> None:
    valido = cnj_sintetico(seq=8)
    digitos = "".join(chr(ord(digito) + 0x0630) for digito in valido.replace("-", "").replace(".", ""))
    with pytest.raises(CnjInvalido):
        validar(digitos)


def test_cnj_dv_e_dataclass_exigem_ascii() -> None:
    digitos_arabicos = "".join(chr(ord(digito) + 0x0630) for digito in "01234567890123456789")
    with pytest.raises(CnjInvalido):
        digito_verificador_esperado(digitos_arabicos)
    with pytest.raises(CnjInvalido):
        Cnj(literal="x", normalizado=digitos_arabicos)


# ------------------------------------------------- webhooks: IP literal total

@pytest.mark.parametrize(
    "url",
    [
        "https://2130706433/x",
        "https://127.1/x",
        "https://0x7f000001/x",
        "https://0177.0.0.1/x",
        "https://8.8.8.8/x",
        "https://[2606:4700::1111]/x",
    ],
)
def test_webhook_rejeita_todo_ip_literal_inclusive_alternativo(url: str) -> None:
    """Formas alternativas de IP não podem passar por hostname (SEC-1)."""
    valido, motivo = validar_destino(url)
    assert valido is False
    assert "IP literal" in motivo


def test_webhook_aceita_hostname_normal() -> None:
    valido, _ = validar_destino("https://api.exemplo.com.br/webhooks")
    assert valido is True


# ------------------------------------------- store: integridade não engolida

def test_store_observacao_invalida_levanta_em_vez_de_silenciar(banco: Banco) -> None:
    """tipo=None viola NOT NULL: deve levantar, não fingir ingestão (LOG-8)."""
    boa = _observacao(_pedido().cnj)
    banco.observacoes.adicionar(boa)
    ruim = replace(boa, tipo=None)
    with pytest.raises(sqlite3.IntegrityError):
        banco.observacoes.adicionar(ruim)
    banco.observacoes.adicionar(boa)  # duplicata legítima segue idempotente
    assert banco.observacoes.contar() == 1


def test_store_instancia_e_parte_invalidas_levantam(banco: Banco) -> None:
    from api_juridica.modelos import Instancia, Parte

    with pytest.raises(sqlite3.IntegrityError):
        banco.processos.registrar_instancia(_pedido().cnj, Instancia(fonte=None))
    with pytest.raises(sqlite3.IntegrityError):
        banco.partes.registrar(
            _pedido().cnj, Parte(nome=None), Proveniencia("fonte_ficticia", MOMENTO, "revisao-1")
        )


# ------------------------------------- jobs: lease é do dono; corrupção é erro

def test_concluir_com_lease_perdido_nao_sobrescreve(banco: Banco) -> None:
    """Worker obsoleto não pode sobrescrever o resultado do novo dono (LOG-1)."""
    from api_juridica.jobs import LeasePerdido

    relogio = Relogio()
    fila = FilaJobs(banco, lease_segundos=60, agora=relogio)
    id_job = fila.submeter(_pedido())
    reserva_a = fila.proximo()
    assert reserva_a is not None
    relogio.avancar(120)
    reserva_b = fila.proximo()
    assert reserva_b is not None and reserva_b.lease_id != reserva_a.lease_id

    # Enquanto B é o dono ATIVO (job ainda EM_EXECUCAO), a escrita de A falha
    # por DONO — não por estado terminal; guard só-estado deixaria passar.
    with pytest.raises(LeasePerdido):
        fila.concluir(
            reserva_a.id,
            reserva_a.lease_id,
            [ResultadoFonte("fonte_ficticia", EstadoCobertura.COMPLETO_NO_ESCOPO)],
        )

    fila.concluir(
        reserva_b.id,
        reserva_b.lease_id,
        [ResultadoFonte("fonte_ficticia", EstadoCobertura.INDISPONIVEL, erro="resposta do dono novo")],
    )
    with pytest.raises(LeasePerdido):
        fila.concluir(
            reserva_a.id,
            reserva_a.lease_id,
            [ResultadoFonte("fonte_ficticia", EstadoCobertura.COMPLETO_NO_ESCOPO)],
        )
    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.resultados[0].erro == "resposta do dono novo"


def test_falhar_com_lease_perdido_nao_reabre_job_concluido(banco: Banco) -> None:
    """Job concluído nunca volta a PENDENTE por falha tardia (LOG-1)."""
    from api_juridica.jobs import LeasePerdido

    relogio = Relogio()
    fila = FilaJobs(banco, lease_segundos=60, agora=relogio)
    id_job = fila.submeter(_pedido())
    reserva_a = fila.proximo()
    assert reserva_a is not None
    relogio.avancar(120)
    reserva_b = fila.proximo()
    assert reserva_b is not None
    fila.concluir(reserva_b.id, reserva_b.lease_id, [])
    with pytest.raises(LeasePerdido):
        fila.falhar(reserva_a.id, reserva_a.lease_id, "falha tardia fictícia")
    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA


def test_resultados_json_vazio_em_job_concluido_e_corrupcao(banco: Banco) -> None:
    """Texto vazio e NULL em job concluído: corrupção explícita, nunca vazio (LOG-11)."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    reserva = fila.proximo()
    assert reserva is not None
    fila.concluir(id_job, reserva.lease_id, [])

    banco._conexao.execute("UPDATE jobs SET resultados_json = ? WHERE id = ?", ("", id_job))
    with pytest.raises(ValueError, match="corrup"):
        fila.obter(id_job)

    banco._conexao.execute("UPDATE jobs SET resultados_json = NULL WHERE id = ?", (id_job,))
    with pytest.raises(ValueError, match="corrup"):
        fila.obter(id_job)


# --------------------------------------------- worker: isolamento por fonte

def test_worker_isola_falha_de_persistencia_na_fonte_defeituosa(banco: Banco) -> None:
    """Observação inválida de uma fonte não pode apagar a coleta da outra (LOG-7)."""
    relogio = Relogio()
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(_pedido())
    cnj = _pedido().cnj
    boa = _observacao(cnj)
    ruim = Observacao(
        id="id_ficticio_ruim", cnj=cnj, tipo="capa", conteudo={"classe": "x"},
        proveniencia=Proveniencia("fonte_ruim", MOMENTO, "revisao-1"),
        hash_conteudo="hash_ficticio", criado_em=MOMENTO.replace(tzinfo=None),
    )
    resultados = [
        ResultadoFonte("fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(boa,)),
        ResultadoFonte("fonte_ruim", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(ruim,)),
    ]
    assert rodar_um(fila, banco, ExecutorFixo(resultados)) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.resultados[0].estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    degradada = visao.resultados[1]
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert "falha ao persistir" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1  # a fonte saudável foi persistida


# ------------------------------------------------------ outbox: fila e teto

def test_outbox_evento_retido_nao_bloqueia_os_posteriores(banco: Banco) -> None:
    """LIMIT antes do corte do teto não pode paralisar a entrega (LOG-2)."""
    primeiro, segundo = _evento(1), _evento(2)
    banco.eventos.enfileirar(primeiro)
    banco.eventos.enfileirar(segundo)
    banco.eventos.registrar_falha(primeiro.id, "teto fictício", MOMENTO)

    entregador = EntregadorFixo(EntregaResultado(True, 200))
    resumo = processar(banco, entregador, limite=1, max_tentativas=1, agora=lambda: MOMENTO)
    assert entregador.recebidos == [segundo]
    assert resumo.entregues == 1
    assert resumo.retidos >= 1


def test_outbox_teto_respeitado_sob_entregas_concorrentes(tmp_path: Path) -> None:
    """Numeração sequencial e teto intactos mesmo com consumidores paralelos (LOG-3)."""
    caminho = tmp_path / "outbox-concorrente.sqlite3"
    with Banco(caminho) as inicial:
        original = _evento()
        inicial.eventos.enfileirar(original)

    barreira = Barrier(2)

    def rodada() -> ResumoOutbox:
        with Banco(caminho) as conexao:
            barreira.wait(timeout=5)
            return processar(
                conexao, EntregadorFixo(EntregaResultado(True, 200)),
                max_tentativas=1, agora=lambda: MOMENTO,
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futuros = [executor.submit(rodada) for _ in range(2)]
        resumos = [futuro.result(timeout=10) for futuro in futuros]

    with Banco(caminho) as verificacao:
        linha = verificacao._conexao.execute(
            "SELECT entregue_em, entregas_tentativas FROM eventos_outbox WHERE id = ?",
            (original.id,),
        ).fetchone()
        assert linha["entregas_tentativas"] <= 1
        numeros = [registro["tentativa"] for registro in verificacao.entregas.historico(original.id)]
        assert numeros == sorted(set(numeros))
        assert all(numero <= 1 for numero in numeros)
    assert sum(resumo.entregues for resumo in resumos) == 1


# ------------------------------------------- datajud: metadados de falha ES

def _pagina_datajud(total: int, hits: list, relacao: str = "eq", **extras) -> bytes:
    import json

    corpo: dict = {"hits": {"total": {"value": total, "relation": relacao}, "hits": hits}}
    corpo.update(extras)
    return json.dumps(corpo).encode("utf-8")


def _hit_datajud(seq: int) -> dict:
    return {"_id": f"id_{seq}", "_source": {"numeroProcesso": cnj_sintetico(seq=seq), "grau": "1"}}


def test_datajud_timed_out_nao_vira_completo() -> None:
    from api_juridica.cnj import validar as validar_cnj
    from api_juridica.fontes.datajud import AdaptadorDataJud

    cnj = validar_cnj(cnj_sintetico(seq=1))
    transporte = TransporteJson(_pagina_datajud(1, [_hit_datajud(1)], timed_out=True))
    resultado = AdaptadorDataJud(transporte, alias="TJ-FICTICIO").consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert "timed_out" in (resultado.erro or "")


def test_datajud_shard_falho_nao_vira_completo() -> None:
    from api_juridica.cnj import validar as validar_cnj
    from api_juridica.fontes.datajud import AdaptadorDataJud

    cnj = validar_cnj(cnj_sintetico(seq=2))
    transporte = TransporteJson(_pagina_datajud(0, [], _shards={"failed": 1, "successful": 9}))
    resultado = AdaptadorDataJud(transporte, alias="TJ-FICTICIO").consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert "shard" in (resultado.erro or "")


def test_datajud_total_gte_nao_declara_completo() -> None:
    from api_juridica.cnj import validar as validar_cnj
    from api_juridica.fontes.datajud import AdaptadorDataJud

    cnj = validar_cnj(cnj_sintetico(seq=3))
    corpo = _pagina_datajud(1, [_hit_datajud(3)], relacao="gte")
    resultado = AdaptadorDataJud(TransporteJson(corpo), alias="TJ-FICTICIO").consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert "limite inferior" in (resultado.resumo.get("aviso") or "")


# --------------------------------------------- djen: identidade da publicação

def _filtros_djen(**overrides) -> FiltrosDjen:
    base = {"inicio": date(2026, 1, 1), "fim": date(2026, 1, 31), "nome_parte": "Empresa Alfa Ltda"}
    base.update(overrides)
    return FiltrosDjen(**base)


def _resposta_djen(itens: list[dict]) -> TransporteJson:
    import json

    return TransporteJson(json.dumps({"conteudo": itens}).encode("utf-8"))


def test_djen_le_numero_processo_do_contrato_e_atribui() -> None:
    """O contrato PCP usa numero_processo; ignorá-lo perde a identidade (LOG-6)."""
    cnj_b = validar(cnj_sintetico(seq=5))
    transporte = _resposta_djen([{"id": "1", "numero_processo": cnj_b.formatado, "texto": "publicação fictícia"}])
    resultado = AdaptadorDjen(transporte).consultar_publicacoes(_filtros_djen())
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.observacoes[0].cnj == cnj_b.normalizado


def test_djen_publicacao_de_outro_processo_nao_e_atribuida_ao_filtro() -> None:
    cnj_a = validar(cnj_sintetico(seq=1))
    cnj_b = validar(cnj_sintetico(seq=2))
    transporte = _resposta_djen([{"id": "1", "numero_processo": cnj_b.formatado, "texto": "x"}])
    filtros = _filtros_djen(numero_processo=cnj_a.formatado)
    resultado = AdaptadorDjen(transporte).consultar_publicacoes(filtros)
    assert resultado.observacoes == ()
    assert resultado.resumo.get("divergentes") == 1


def test_djen_numero_invalido_no_item_nao_herd_a_identidade_do_filtro() -> None:
    cnj_a = validar(cnj_sintetico(seq=1))
    transporte = _resposta_djen([{"id": "1", "numero_processo": "numero-malformado", "texto": "x"}])
    resultado = AdaptadorDjen(transporte).consultar_publicacoes(_filtros_djen(numero_processo=cnj_a.formatado))
    assert resultado.observacoes == ()
    assert resultado.resumo.get("invalidos") == 1


def test_djen_item_sem_identidade_em_consulta_nominal_fica_explicito() -> None:
    transporte = _resposta_djen([{"id": "1", "texto": "publicação sem processo"}])
    resultado = AdaptadorDjen(transporte).consultar_publicacoes(_filtros_djen())
    assert resultado.observacoes == ()
    assert resultado.resumo.get("sem_identidade") == 1
    assert all(obs.cnj for obs in resultado.observacoes)  # nunca cnj vazio


# ------------------------------------------- astrea: CSV estruturalmente ruim

def test_astrea_csv_com_aspas_nao_fechadas_e_recusado(tmp_path: Path) -> None:
    """Falha estrutural do arquivo é recusa, nunca falsas ausências (LOG-10)."""
    caminho = tmp_path / "exportacao.csv"
    conteudo = "Número,Tipo\n" + cnj_sintetico(seq=1) + ",Processo\n\"entrada sem fechamento"
    caminho.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ValueError, match="estrutura CSV"):
        ler_exportacao_csv(caminho)


# ============ segunda rodada: reprovações da verificação independente ============

@pytest.mark.parametrize(
    "url",
    ["https://%31%32%37.0.0.1/x", "https://１２７.０.０.１/x"],
)
def test_webhook_rejeita_hostname_codificado_ou_unicode(url: str) -> None:
    """Host com codificação percentual ou dígitos de largura plena não passam."""
    valido, motivo = validar_destino(url)
    assert valido is False
    assert "hostname inválido" in motivo


class TransportePaginado:
    """Devolva páginas distintas por chamada, sem qualquer rede."""

    def __init__(self, corpos: list[bytes]) -> None:
        self._corpos = corpos
        self.chamadas = 0

    def requisitar(self, metodo: str, url: str, *, cabecalhos=None, corpo=None) -> RespostaTransporte:
        indice = min(self.chamadas, len(self._corpos) - 1)
        self.chamadas += 1
        return RespostaTransporte(200, self._corpos[indice])


def test_datajud_relation_gte_em_pagina_posterior_nao_declara_completo() -> None:
    """Uma única página 'gte' em qualquer posição invalida a completude."""
    from api_juridica.cnj import validar as validar_cnj
    from api_juridica.fontes.datajud import AdaptadorDataJud

    cnj = validar_cnj(cnj_sintetico(seq=11))
    pagina_um = _pagina_datajud(2, [_hit_datajud(11)], relacao="eq")
    pagina_dois = _pagina_datajud(2, [_hit_datajud(11)], relacao="gte")
    transporte = TransportePaginado([pagina_um, pagina_dois])
    resultado = AdaptadorDataJud(transporte, alias="TJ-FICTICIO", limite_pagina=1).consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert "limite inferior" in (resultado.resumo.get("aviso") or "")
    assert resultado.resumo["relacao_total"] == "gte"


def test_worker_degrada_fonte_com_resultado_nao_serializavel(banco: Banco) -> None:
    """Resumo não serializável degrada só a fonte culpada; job conclui (LOG-7 completa)."""
    from datetime import date

    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    ruim = ResultadoFonte(
        "fonte_ruim", EstadoCobertura.COMPLETO_NO_ESCOPO, resumo={"dia": date(2026, 1, 5)}
    )
    assert rodar_um(fila, banco, ExecutorFixo([boa, ruim])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.resultados[0].estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    degradada = visao.resultados[1]
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1  # a fonte saudável foi persistida


def test_store_violacao_fora_da_chave_de_idempotencia_estoura(banco: Banco) -> None:
    """id=None viola NOT NULL mesmo com conteúdo duplicado: deve estourar (LOG-8 completa)."""
    boa = _observacao(_pedido().cnj)
    banco.observacoes.adicionar(boa)
    sem_id = replace(boa, id=None)
    with pytest.raises(sqlite3.IntegrityError):
        banco.observacoes.adicionar(sem_id)
    # duplicata legítima (id diferente, mesmo conteúdo) continua no-op
    banco.observacoes.adicionar(replace(boa, id="outro_id_ficticio"))
    assert banco.observacoes.contar() == 1


def test_banco_antigo_recebe_lease_id_por_migracao_nova(tmp_path: Path) -> None:
    """Banco criado antes da migração 3 é reaberto e passa a reservar jobs."""
    import api_juridica.store as modulo_store
    from api_juridica.jobs import LeasePerdido  # noqa: F401 — assegura registro da migração

    caminho = tmp_path / "duravel.sqlite3"
    guardado = dict(modulo_store._MIGRACOES)  # emula o código antigo (sem v3)
    del modulo_store._MIGRACOES[3]
    try:
        with Banco(caminho):
            pass
    finally:
        modulo_store._MIGRACOES.clear()
        modulo_store._MIGRACOES.update(guardado)

    with sqlite3.connect(caminho) as leitura:
        colunas = {linha[1] for linha in leitura.execute("PRAGMA table_info(jobs)")}
        assert "lease_id" not in colunas  # banco antigo, de fato

    with Banco(caminho) as reaberto:
        fila = FilaJobs(reaberto)
        id_job = fila.submeter(_pedido(21))
        reserva = fila.proximo()
        assert reserva is not None and reserva.lease_id
        fila.concluir(id_job, reserva.lease_id, [])
        visao = fila.obter(id_job)
        assert visao is not None and visao.estado is EstadoExecucao.CONCLUIDA


def test_djen_filtro_de_processo_somente_espacos_nao_invalida_publicacoes() -> None:
    """Filtro de processo só com espaços é omitido da query e da identidade."""
    cnj_b = validar(cnj_sintetico(seq=6))
    transporte = _resposta_djen([{"id": "1", "numeroProcesso": cnj_b.formatado, "texto": "x"}])
    filtros = _filtros_djen(numero_processo="   ")
    resultado = AdaptadorDjen(transporte).consultar_publicacoes(filtros)
    assert resultado.observacoes[0].cnj == cnj_b.normalizado
    assert resultado.resumo.get("invalidos") is None
    assert "numeroProcesso" not in transporte.chamadas[0]["url"].split("?")[1]


def test_outbox_falhas_concorrentes_numeram_sem_repetir_nem_estourar(tmp_path: Path) -> None:
    """Duas entregas falhas concorrentes: tentativas 1 e 2, teto intacto."""
    caminho = tmp_path / "outbox-falhas-concorrentes.sqlite3"
    with Banco(caminho) as inicial:
        inicial.eventos.enfileirar(_evento(3))

    barreira = Barrier(2)

    def rodada() -> None:
        with Banco(caminho) as conexao:
            barreira.wait(timeout=5)
            processar(
                conexao,
                EntregadorFixo(EntregaResultado(False, 500, "falha fictícia")),
                max_tentativas=2,
                agora=lambda: MOMENTO,
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futuros = [executor.submit(rodada) for _ in range(2)]
        for futuro in futuros:
            futuro.result(timeout=10)

    with Banco(caminho) as verificacao:
        # o id é gerado novo a cada _evento(); busque pelo único pendente
        linha = verificacao._conexao.execute(
            "SELECT entregue_em, entregas_tentativas FROM eventos_outbox WHERE entregue_em IS NULL"
        ).fetchone()
        assert linha is not None
        assert linha["entregas_tentativas"] == 2
        numeros = [registro["tentativa"] for registro in verificacao.entregas.historico(
            verificacao.eventos.pendentes(1)[0].id
        )]
        assert numeros == [1, 2]


def test_worker_degrada_fonte_com_resumo_e_conteudo_nao_serializaveis(banco: Banco) -> None:
    """Falha dupla (persistência + resumo) degrada a fonte uma vez, limpando tudo (item 3 final)."""
    from datetime import date

    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    ruim = ResultadoFonte(
        "fonte_ruim", EstadoCobertura.COMPLETO_NO_ESCOPO,
        resumo={"dia": date(2026, 1, 5)},
        observacoes=(Observacao.criar(
            _pedido().cnj, "capa", {"dia": date(2026, 1, 5)},
            Proveniencia("fonte_ruim", MOMENTO, "revisao-2"), MOMENTO,
        ),),
    )
    assert rodar_um(fila, banco, ExecutorFixo([boa, ruim])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = visao.resultados[1]
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.resumo == {}  # degradado limpo: serializável por construção
    assert degradada.observacoes == ()
    # com validação ANTES da persistência, o date no resumo falha já na validação
    # (nada da fonte defeituosa chega ao banco — melhor que degradar pós-fato)
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1  # a fonte saudável permanece intacta


def test_worker_degrada_fonte_com_resumo_circular(banco: Banco) -> None:
    """Referência circular no resumo não derruba o job: RecursionError é isolado na fonte."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    circular: dict = {}
    circular["eu"] = circular
    ruim = ResultadoFonte("fonte_circular", EstadoCobertura.COMPLETO_NO_ESCOPO, resumo=circular)
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    assert rodar_um(fila, banco, ExecutorFixo([ruim, boa])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = visao.resultados[0]
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.resumo == {}
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1


def _resumo_profundo(niveis: int) -> dict:
    """Resumo acíclico aninhado além de qualquer limite de recursão."""
    raiz: dict = {}
    atual = raiz
    for _ in range(niveis):
        atual["filho"] = {}
        atual = atual["filho"]
    return raiz


@pytest.mark.parametrize("ordem", [["ruim", "boa"], ["boa", "ruim"]])
def test_worker_degrada_fonte_com_resumo_profundamente_aninhado(banco: Banco, ordem: list) -> None:
    """Aninhamento além do limite de recursão não derruba o job (validação no agregado real)."""
    import sys

    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    ruim = ResultadoFonte(
        "fonte_profunda", EstadoCobertura.COMPLETO_NO_ESCOPO,
        resumo=_resumo_profundo(sys.getrecursionlimit() * 2),
    )
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    fontes = {"ruim": ruim, "boa": boa}
    assert rodar_um(fila, banco, ExecutorFixo([fontes[chave] for chave in ordem])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = next(r for r in visao.resultados if r.fonte == "fonte_profunda")
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.resumo == {}
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1  # a fonte saudável permanece intacta


@pytest.mark.parametrize("ordem", [["ruim", "boa"], ["boa", "ruim"]])
def test_worker_degrada_fonte_com_surrogate_unicode_no_resumo(banco: Banco, ordem: list) -> None:
    """Surrogate isolado passa no dumps em str, mas o SQLite rejeita: fonte degradada."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    ruim = ResultadoFonte(
        "fonte_surrogate", EstadoCobertura.COMPLETO_NO_ESCOPO, resumo={"caracter": "\ud800"}
    )
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    fontes = {"ruim": ruim, "boa": boa}
    assert rodar_um(fila, banco, ExecutorFixo([fontes[chave] for chave in ordem])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = next(r for r in visao.resultados if r.fonte == "fonte_surrogate")
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.resumo == {}
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1


def test_worker_degrada_fonte_com_surrogate_no_conteudo_da_observacao(banco: Banco) -> None:
    """Surrogate no conteúdo: `Observacao.criar` já rejeita na fronteira do modelo;
    um adaptador que construa a observação direto cai na validação — e nunca
    entra no banco, porque a validação agora precede a persistência."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    ruim = ResultadoFonte(
        "fonte_surrogate_obs", EstadoCobertura.COMPLETO_NO_ESCOPO,
        observacoes=(Observacao(
            id="id_surrogate_ficticio", cnj=_pedido().cnj, tipo="capa",
            conteudo={"caracter": "\ud800"},
            proveniencia=Proveniencia("fonte_surrogate_obs", MOMENTO, "revisao-4"),
            hash_conteudo="hash_ficticio", criado_em=MOMENTO,
        ),),
    )
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    assert rodar_um(fila, banco, ExecutorFixo([boa, ruim])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    degradada = next(r for r in visao.resultados if r.fonte == "fonte_surrogate_obs")
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.observacoes == ()
    assert banco.observacoes.contar() == 1  # só a fonte saudável persistiu


@pytest.mark.parametrize("ordem", [["ruim", "boa"], ["boa", "ruim"]])
def test_worker_degrada_fonte_cujo_nome_contem_surrogate(banco: Banco, ordem: list) -> None:
    """Surrogate no NOME da fonte não derruba o job; o nome é sanitizado no fallback."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    ruim = ResultadoFonte("fonte_\ud800", EstadoCobertura.COMPLETO_NO_ESCOPO)  # type: ignore[arg-type]
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    fontes = {"ruim": ruim, "boa": boa}
    assert rodar_um(fila, banco, ExecutorFixo([fontes[chave] for chave in ordem])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = next(r for r in visao.resultados if "fonte_boa" not in r.fonte)
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert "\ud800" not in degradada.fonte  # sanitizado: UTF-8 real
    assert degradada.fonte.encode("utf-8")  # armazenável
    assert "não serializável" in (degradada.erro or "")
    assert banco.observacoes.contar() == 1


@pytest.mark.parametrize("valor_nao_finito", [float("inf"), float("nan")])
@pytest.mark.parametrize("ordem", [["ruim", "boa"], ["boa", "ruim"]])
def test_worker_rejeita_numeros_nao_finitos_no_json_do_resultado(
    banco: Banco, valor_nao_finito: float, ordem: list
) -> None:
    """inf/NaN não são JSON: a fonte é degradada antes de persistir, e o job conclui.

    A API responde com allow_nan=False — qualquer inf/NaN armazenado tornaria o
    resultado INTEIRO (inclusive a fonte saudável) inacessível via HTTP 500.
    """
    fila = FilaJobs(banco)
    id_job = fila.submeter(_pedido())
    ruim = ResultadoFonte(
        "fonte_infinita", EstadoCobertura.COMPLETO_NO_ESCOPO,
        resumo={"valor": valor_nao_finito},
    )
    boa = ResultadoFonte(
        "fonte_boa", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(_observacao(_pedido().cnj),)
    )
    fontes = {"ruim": ruim, "boa": boa}
    assert rodar_um(fila, banco, ExecutorFixo([fontes[chave] for chave in ordem])) is True

    visao = fila.obter(id_job)
    assert visao is not None
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    degradada = next(r for r in visao.resultados if r.fonte == "fonte_infinita")
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.resumo == {}
    assert "não serializável" in (degradada.erro or "")
    # o job INTEIRO permanece servível como JSON estrito (como a API exige)
    import json as _json

    from api_juridica.modelos import para_dict

    _json.dumps(para_dict(visao), ensure_ascii=False, allow_nan=False)
    assert banco.observacoes.contar() == 1
