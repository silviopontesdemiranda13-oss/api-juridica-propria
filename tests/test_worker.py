"""Contrato offline do consumidor e da distinção entre falha e vazio."""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from api_juridica.cnj import Cnj, validar
from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.jobs import FilaJobs
from api_juridica.modelos import Observacao, PedidoConsulta, Proveniencia, ResultadoFonte, VisaoJob
from api_juridica.store import Banco
from api_juridica.worker import ExecutorComposto, rodar_ciclo, rodar_um
from uteis import cnj_com_dv_errado, cnj_sintetico

MOMENTO = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)


def agora_fixo() -> datetime:
    """Fixa o relógio do consumidor sem pausas reais."""
    return MOMENTO


def pedido(seq: int = 1) -> PedidoConsulta:
    """Cria uma solicitação inteiramente fictícia."""
    return PedidoConsulta("consulta_cnj", validar(cnj_sintetico(seq=seq)).normalizado, "ator_ficticio", MOMENTO)


def _visao_job(fila: FilaJobs, id_job: str) -> VisaoJob:
    """Exige a presença do job antes de inspecionar o estado persistido."""
    visao = fila.obter(id_job)
    assert visao is not None
    return visao


def observacao() -> Observacao:
    """Gera observação sintética com proveniência explícita."""
    return Observacao.criar(
        pedido().cnj, "capa", {"classe": "Ação fictícia"},
        Proveniencia("fonte_ficticia", MOMENTO, "teste-1"), MOMENTO,
    )


class ExecutorFixo:
    """Registra pedidos e devolve resultados sem consultar fontes reais."""

    def __init__(self, resultados: list[ResultadoFonte]) -> None:
        """Guarda os resultados e inicia o histórico de pedidos."""
        self.resultados = resultados
        self.pedidos: list[PedidoConsulta] = []

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        """Devolve os resultados de teste e registra o pedido recebido."""
        self.pedidos.append(pedido)
        return self.resultados


class ExecutorQueFalha:
    """Simula uma exceção que não pode ser confundida com lista vazia."""

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        """Levanta uma falha de execução fictícia."""
        raise RuntimeError("falha fictícia no executor")


class AdaptadorOk:
    """Exige o objeto CNJ validado usado pelos adaptadores existentes."""

    nome = "fonte_ficticia"
    versao = "teste-1"

    def __init__(self) -> None:
        """Inicializa o histórico de CNJs recebidos."""
        self.recebidos: list[Cnj] = []

    def consultar_cnj(self, cnj: Cnj) -> ResultadoFonte:
        """Registra o CNJ validado e devolve cobertura local fictícia."""
        self.recebidos.append(cnj)
        return ResultadoFonte(self.nome, EstadoCobertura.COMPLETO_NO_ESCOPO, resumo={"cnj": cnj.normalizado})


class AdaptadorQueFalha:
    """Fonte quebrada não deve impedir a consulta de outras fontes."""

    nome = "fonte_quebrada"
    versao = "teste-1"

    def consultar_cnj(self, cnj: Cnj) -> ResultadoFonte:
        """Simula falha inesperada de um adaptador homologado."""
        raise RuntimeError("falha fictícia no adaptador")


class AdaptadorSemConsulta:
    """Representa uma fonte que ainda não oferece consulta por CNJ."""

    nome = "fonte_sem_consulta"
    versao = "teste-1"


@pytest.fixture
def banco(tmp_path: Path) -> Iterator[Banco]:
    """Fecha o banco de teste mesmo após uma falha de asserção."""
    instancia = Banco(tmp_path / "worker.sqlite3")
    try:
        yield instancia
    finally:
        instancia.fechar()


def test_worker_conclui_com_cobertura_parcial_e_observacao(banco: Banco) -> None:
    """Conclusão técnica mantém a indisponibilidade por fonte visível."""
    obs = observacao()
    resultados = [
        ResultadoFonte("fonte_ficticia", EstadoCobertura.COMPLETO_NO_ESCOPO, observacoes=(obs,)),
        ResultadoFonte("fonte_quebrada", EstadoCobertura.INDISPONIVEL, erro="indisponibilidade fictícia"),
    ]
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    executor = ExecutorFixo(resultados)
    assert rodar_um(fila, banco, executor) is True
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.resultados == tuple(resultados)
    assert banco.observacoes.por_cnj(pedido().cnj) == [obs]
    assert executor.pedidos == [pedido()]
    assert visao.iniciado_em == MOMENTO
    assert visao.concluido_em == MOMENTO


def test_ingestao_repetida_e_idempotente_por_hash(banco: Banco) -> None:
    """Jobs distintos não duplicam o mesmo conteúdo da mesma fonte."""
    fila = FilaJobs(banco, agora=agora_fixo)
    obs = observacao()
    fila.submeter(pedido())
    assert rodar_um(fila, banco, ExecutorFixo([
        ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(obs,)),
    ]))
    fila.submeter(pedido())
    repetida = replace(obs, id="outro_id_ficticio", criado_em=MOMENTO + timedelta(seconds=1))
    assert rodar_um(fila, banco, ExecutorFixo([
        ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(repetida,)),
    ]))
    assert banco.observacoes.contar() == 1
    assert banco.observacoes.por_cnj(pedido().cnj) == [obs]


def test_worker_registra_falha_e_esgota_tentativas(banco: Banco, caplog: pytest.LogCaptureFixture) -> None:
    """Exceção preserva o job e o diagnóstico até a falha terminal."""
    fila = FilaJobs(banco, max_tentativas=3, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    executor = ExecutorQueFalha()
    for tentativa in range(1, 4):
        assert rodar_um(fila, banco, executor) is True
        visao = _visao_job(fila, id_job)
        assert visao.tentativas == tentativa
        assert visao.erro == "RuntimeError: falha fictícia no executor"
        assert visao.estado is (EstadoExecucao.PENDENTE if tentativa < 3 else EstadoExecucao.FALHOU)
        assert visao.resultados == ()
    assert rodar_um(fila, banco, executor) is False
    assert any(registro.exc_info for registro in caplog.records)
    assert "falha fictícia no executor" in caplog.text


def test_worker_vazio_nao_chama_executor(banco: Banco) -> None:
    """A ausência real de jobs é diferente de erro na execução."""
    executor = ExecutorFixo([])
    assert rodar_um(FilaJobs(banco, agora=agora_fixo), banco, executor) is False
    assert executor.pedidos == []


def test_executor_com_composto_sem_metodo_e_nao_verificado() -> None:
    """Fonte sem capacidade de consulta explicita a limitação."""
    resultado = ExecutorComposto({"chave_ficticia": AdaptadorSemConsulta()}).executar(pedido())
    assert resultado == [ResultadoFonte(
        "fonte_sem_consulta", EstadoCobertura.NAO_VERIFICADO,
        erro="adaptador não implementa consulta por CNJ",
    )]


def test_executor_usa_chave_quando_adaptador_nao_tem_nome() -> None:
    """Objetos sem metadados ainda deixam a fonte identificável."""
    resultado = ExecutorComposto({"fonte_sem_metadados": object()}).executar(pedido())
    assert resultado[0].fonte == "fonte_sem_metadados"
    assert resultado[0].estado is EstadoCobertura.NAO_VERIFICADO


def test_executor_passa_cnj_validado_para_adaptador() -> None:
    """O contrato real das fontes recebe Cnj, não texto reparado."""
    adaptador = AdaptadorOk()
    resultados = ExecutorComposto({"alias_ficticio": adaptador}).executar(pedido())
    assert adaptador.recebidos == [validar(pedido().cnj)]
    assert resultados[0].estado is EstadoCobertura.COMPLETO_NO_ESCOPO


def test_adaptador_quebrado_nao_derruba_job(banco: Banco, caplog: pytest.LogCaptureFixture) -> None:
    """Uma fonte indisponível não apaga a coleta das demais."""
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    ok = AdaptadorOk()
    executor = ExecutorComposto({"quebrada": AdaptadorQueFalha(), "ok": ok})
    assert rodar_um(fila, banco, executor)
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.tentativas == 0
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.resultados[0] == ResultadoFonte(
        "fonte_quebrada", EstadoCobertura.INDISPONIVEL,
        erro="exceção não tratada no adaptador: RuntimeError: falha fictícia no adaptador",
    )
    assert ok.recebidos == [validar(pedido().cnj)]
    assert any(registro.exc_info for registro in caplog.records)


@pytest.mark.parametrize("valor_invalido", [None, [], {}])
def test_retorno_invalido_de_fonte_fica_indisponivel(
    banco: Banco, valor_invalido: object, caplog: pytest.LogCaptureFixture,
) -> None:
    """Uma fonte que viola o contrato não derruba o job nem vira vazio."""
    class AdaptadorInvalido:
        """Retorna deliberadamente um valor fora do contrato da fonte."""

        nome = "fonte_invalida"

        def consultar_cnj(self, cnj: Cnj) -> object:
            """Devolve o valor inválido da reprodução determinística."""
            return valor_invalido

    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    executor = ExecutorComposto({"invalido": AdaptadorInvalido(), "ok": AdaptadorOk()})
    assert rodar_um(fila, banco, executor)
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.resultados[0] == ResultadoFonte(
        "fonte_invalida", EstadoCobertura.INDISPONIVEL,
        erro="exceção não tratada no adaptador: TypeError: adaptador deve devolver ResultadoFonte",
    )
    assert any(registro.exc_info for registro in caplog.records)


def test_sem_adaptadores_conclui_com_cobertura_nao_verificada(banco: Banco) -> None:
    """Sem fontes homologadas, conclusão não significa busca exaustiva."""
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    executor = ExecutorComposto({})
    assert executor.executar(pedido()) == []
    assert rodar_um(fila, banco, executor)
    assert _visao_job(fila, id_job).estado is EstadoExecucao.CONCLUIDA
    assert _visao_job(fila, id_job).cobertura_resumida is EstadoCobertura.NAO_VERIFICADO


@pytest.mark.parametrize("cnj_invalido", [cnj_sintetico() + "!", cnj_com_dv_errado()])
def test_cnj_invalido_falha_antes_de_consultar_fontes(cnj_invalido: str) -> None:
    """Formato e DV são validados antes de qualquer adaptação."""
    adaptador = AdaptadorOk()
    executor = ExecutorComposto({"ok": adaptador})
    with pytest.raises(ValueError):
        executor.executar(replace(pedido(), cnj=cnj_invalido))
    assert adaptador.recebidos == []


def test_worker_preserva_pedido_invalido_com_falha_explicita(banco: Banco) -> None:
    """Nem um CNJ inválido pode desaparecer silenciosamente da fila."""
    fila = FilaJobs(banco, agora=agora_fixo)
    requisicao = replace(pedido(), cnj=cnj_sintetico() + "!")
    id_job = fila.submeter(requisicao)
    assert rodar_um(fila, banco, ExecutorComposto({}))
    assert _visao_job(fila, id_job).estado is EstadoExecucao.PENDENTE
    assert _visao_job(fila, id_job).tentativas == 1
    assert "CnjInvalido" in (_visao_job(fila, id_job).erro or "")


def test_ciclo_processa_varios_e_respeita_max_jobs(banco: Banco) -> None:
    """O limite conta jobs efetivamente processados, sem consumir o próximo."""
    fila = FilaJobs(banco, agora=agora_fixo)
    ids = [fila.submeter(pedido(seq)) for seq in range(1, 5)]
    executor = ExecutorFixo([])
    assert rodar_ciclo(fila, banco, executor, max_jobs=2) == 2
    assert [_visao_job(fila, id_job).estado for id_job in ids] == [
        EstadoExecucao.CONCLUIDA, EstadoExecucao.CONCLUIDA,
        EstadoExecucao.PENDENTE, EstadoExecucao.PENDENTE,
    ]
    assert len(executor.pedidos) == 2
    assert rodar_ciclo(fila, banco, executor) == 2
    assert rodar_ciclo(fila, banco, executor) == 0


def test_ciclo_zero_nao_reserva_job(banco: Banco) -> None:
    """Limite zero preserva a fila sem chamada ao executor."""
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    executor = ExecutorFixo([])
    assert rodar_ciclo(fila, banco, executor, max_jobs=0) == 0
    assert _visao_job(fila, id_job).estado is EstadoExecucao.PENDENTE
    assert executor.pedidos == []


def test_ciclo_recusa_limite_negativo(banco: Banco) -> None:
    """Configuração inválida não equivale a fila vazia."""
    with pytest.raises(ValueError):
        rodar_ciclo(FilaJobs(banco), banco, ExecutorFixo([]), max_jobs=-1)


def test_ciclo_conta_retentativas_ate_falha_terminal(banco: Banco) -> None:
    """Falhas não interrompem o ciclo e respeitam o teto da fila."""
    fila = FilaJobs(banco, max_tentativas=3, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    assert rodar_ciclo(fila, banco, ExecutorQueFalha()) == 3
    assert _visao_job(fila, id_job).estado is EstadoExecucao.FALHOU
    assert _visao_job(fila, id_job).tentativas == 3


@pytest.mark.parametrize("ciclo", [False, True])
def test_recuperacao_de_leases_ocorre_uma_vez_por_chamada(
    banco: Banco, monkeypatch: pytest.MonkeyPatch, ciclo: bool,
) -> None:
    """Ciclo recupera leases uma vez, mesmo ao processar vários jobs."""
    fila = FilaJobs(banco, agora=agora_fixo)
    primeiro = fila.submeter(pedido(1))
    fila.submeter(pedido(2))
    fila.proximo()
    banco._conexao.execute(
        "UPDATE jobs SET lease_expira_em = ? WHERE id = ?",
        ((MOMENTO - timedelta(seconds=1)).isoformat(timespec="microseconds"), primeiro),
    )
    chamadas: list[int] = []
    original = fila.expirar_leases

    def expirar() -> int:
        """Conta recuperações sem substituir o comportamento real."""
        chamadas.append(1)
        return original()

    monkeypatch.setattr(fila, "expirar_leases", expirar)
    if ciclo:
        assert rodar_ciclo(fila, banco, ExecutorFixo([])) == 2
    else:
        assert rodar_um(fila, banco, ExecutorFixo([]))
    assert chamadas == [1]
    assert _visao_job(fila, primeiro).estado is EstadoExecucao.CONCLUIDA


def test_falha_na_persistencia_degrada_somente_a_fonte_defeituosa(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    """Observação inválida degrada a própria fonte; o job conclui e documenta."""
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    primeira = observacao()
    segunda = Observacao.criar(pedido().cnj, "publicacao", {"texto": "Publicação fictícia"}, primeira.proveniencia, MOMENTO)
    adicionar = banco.observacoes.adicionar

    def falhar_na_segunda(obs: Observacao) -> None:
        """Preserva uma primeira escrita real antes da falha fictícia."""
        if obs.id == segunda.id:
            raise RuntimeError("falha fictícia de persistência")
        adicionar(obs)

    monkeypatch.setattr(banco.observacoes, "adicionar", falhar_na_segunda)
    executor = ExecutorFixo([ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(primeira, segunda))])
    assert rodar_um(fila, banco, executor)
    assert banco.observacoes.contar() == 0  # transação da fonte foi desfeita
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.tentativas == 0
    degradada = visao.resultados[0]
    assert degradada.estado is EstadoCobertura.INDISPONIVEL
    assert degradada.observacoes == ()
    assert "falha ao persistir" in (degradada.erro or "")
    assert "falha fictícia de persistência" in (degradada.erro or "")


def test_falha_ao_concluir_mantem_ingestao_idempotente_e_reabre_job(banco: Banco, monkeypatch: pytest.MonkeyPatch) -> None:
    """Conclusão falha depois da ingestão: observações idempotentes ficam e o job reabre.

    Na retentativa a ingestão é idempotente por hash — nada se perde nem
    duplica; o erro é da conclusão, não da coleta.
    """
    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    concluir = fila.concluir

    def concluir_com_falha(id: str, lease_id: str, resultados: list[ResultadoFonte]) -> None:
        """Falha antes de qualquer escrita de conclusão."""
        raise RuntimeError("falha fictícia antes de concluir")

    monkeypatch.setattr(fila, "concluir", concluir_com_falha)
    executor = ExecutorFixo([
        ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(observacao(),)),
    ])
    assert rodar_um(fila, banco, executor)
    assert banco.observacoes.contar() == 1  # ingestão idempotente já confirmada
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.PENDENTE
    assert visao.tentativas == 1
    assert visao.resultados == ()


def test_interrupcao_de_processo_nao_e_engolida(banco: Banco) -> None:
    """Só exceções normais são convertidas em falha; lease permite retomada."""
    class ExecutorInterrompido:
        """Simula encerramento abrupto, sem rede nem relógio real."""

        def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
            """Interrompe o consumidor como um processo encerrado."""
            raise KeyboardInterrupt()

    fila = FilaJobs(banco, agora=agora_fixo)
    id_job = fila.submeter(pedido())
    with pytest.raises(KeyboardInterrupt):
        rodar_um(fila, banco, ExecutorInterrompido())
    assert _visao_job(fila, id_job).estado is EstadoExecucao.EM_EXECUCAO
    assert _visao_job(fila, id_job).tentativas == 0
