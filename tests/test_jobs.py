"""Contrato offline da fila durável, com relógio e números fictícios."""
from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.jobs import FilaJobs, JobRecord
from api_juridica.modelos import Observacao, PedidoConsulta, Proveniencia, ResultadoFonte, VisaoJob
from api_juridica.store import Banco
from uteis import cnj_sintetico

MOMENTO = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)


class Relogio:
    """Avança instantes determinísticos sem dormir."""

    def __init__(self, instante: datetime = MOMENTO) -> None:
        """Inicializa o instante do relógio fictício."""
        self.instante = instante

    def __call__(self) -> datetime:
        """Devolve o instante configurado."""
        return self.instante

    def avancar(self, segundos: int) -> None:
        """Avança o relógio de teste."""
        self.instante += timedelta(seconds=segundos)


def pedido(seq: int = 1, criado_por: str = "ator_ficticio") -> PedidoConsulta:
    """Monta um pedido com CNJ exclusivamente sintético."""
    return PedidoConsulta("consulta_cnj", validar(cnj_sintetico(seq=seq)).normalizado, criado_por, MOMENTO)


def _visao_job(fila: FilaJobs, id_job: str) -> VisaoJob:
    """Exige a presença de um job conhecido antes de examinar seus campos."""
    visao = fila.obter(id_job)
    assert visao is not None
    return visao


def _reservar(fila: FilaJobs) -> JobRecord:
    """Exige a reserva esperada e deixa ausências como falhas explícitas."""
    reserva = fila.proximo()
    assert reserva is not None
    return reserva


def observacao() -> Observacao:
    """Preenche todos os campos da proveniência para detectar perdas."""
    return Observacao.criar(
        cnj=pedido().cnj,
        tipo="capa",
        conteudo={"classe": "Ação fictícia", "movimentos": [{"nome": "Distribuição"}]},
        proveniencia=Proveniencia(
            fonte="fonte_ficticia", coletado_em=MOMENTO, versao_adaptador="teste-1",
            id_externo="origem_ficticia", tribunal="TJ-FICTICIO", grau="1",
            janela_consulta="2026-01", cursor_paginacao="pagina_ficticia",
            atualizacao_origem_em=MOMENTO - timedelta(days=1),
            filtros={"cnj": pedido().cnj, "limite": 10},
        ),
        criado_em=MOMENTO,
    )


@pytest.fixture
def banco(tmp_path: Path) -> Iterator[Banco]:
    """Mantém o SQLite no diretório temporário e sempre o fecha."""
    instancia = Banco(tmp_path / "jobs.sqlite3")
    try:
        yield instancia
    finally:
        instancia.fechar()


@pytest.fixture
def relogio() -> Relogio:
    """Fornece um relógio novo para cada teste."""
    return Relogio()


def test_submeter_devolve_uuid_e_visao_pendente(banco: Banco, relogio: Relogio) -> None:
    """Um pedido novo fica durável e explicitamente pendente."""
    fila = FilaJobs(banco, agora=relogio)
    requisicao = pedido()
    id_job = fila.submeter(requisicao)
    assert UUID(id_job).hex == id_job
    assert _visao_job(fila, id_job) == VisaoJob(
        id=id_job, tipo=requisicao.tipo, cnj=requisicao.cnj, criado_por=requisicao.criado_por,
        criado_em=MOMENTO, estado=EstadoExecucao.PENDENTE,
    )
    assert _visao_job(fila, id_job).cobertura_resumida is EstadoCobertura.NAO_VERIFICADO
    versoes = [linha[0] for linha in banco._conexao.execute("SELECT versao FROM _migracoes ORDER BY versao")]
    assert 2 in versoes  # migração dos jobs aplicada
    assert versoes == sorted(set(versoes))  # cada versão exatamente uma vez, em ordem


def test_submissao_pendente_e_idempotente(banco: Banco, relogio: Relogio) -> None:
    """A identidade ignora o novo instante e conserva o pedido original."""
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(pedido())
    assert fila.submeter(replace(pedido(), criado_em=MOMENTO + timedelta(days=1))) == id_job
    assert _visao_job(fila, id_job).criado_em == MOMENTO
    assert banco._conexao.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


@pytest.mark.parametrize("campo", ["criado_por", "tipo", "cnj"])
def test_identidades_distintas_geram_jobs_distintos(banco: Banco, campo: str) -> None:
    """Cada componente da chave de idempotência participa da comparação."""
    fila = FilaJobs(banco)
    original = pedido()
    modificado = {
        "criado_por": replace(original, criado_por="outro_ator_ficticio"),
        "tipo": replace(original, tipo="atualizacao_cnj"),
        "cnj": pedido(seq=2),
    }[campo]
    assert fila.submeter(original) != fila.submeter(modificado)


@pytest.mark.parametrize("destino", ["execucao", "concluida", "cancelada", "falhou"])
def test_idempotencia_so_reutiliza_pendentes(banco: Banco, destino: str) -> None:
    """Um job fora da fila pendente não bloqueia nova solicitação."""
    fila = FilaJobs(banco, max_tentativas=1)
    id_job = fila.submeter(pedido())
    if destino == "cancelada":
        assert fila.cancelar(id_job)
    else:
        reserva = _reservar(fila)
        assert reserva.id == id_job
        if destino == "concluida":
            fila.concluir(id_job, reserva.lease_id, [])
        elif destino == "falhou":
            fila.falhar(id_job, reserva.lease_id, "falha fictícia")
    assert fila.submeter(pedido()) != id_job


def test_obter_ausente_nao_inventa_job(banco: Banco) -> None:
    """A ausência de id é o único caso de retorno vazio."""
    assert FilaJobs(banco).obter("id_ficticio_ausente") is None


def test_cancelar_apenas_uma_vez(banco: Banco, relogio: Relogio) -> None:
    """Cancelamento retira somente um job pendente."""
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(pedido())
    assert fila.cancelar(id_job) is True
    assert fila.cancelar(id_job) is False
    assert fila.cancelar("id_ficticio_ausente") is False
    assert _visao_job(fila, id_job).estado is EstadoExecucao.CANCELADA
    assert fila.proximo() is None


@pytest.mark.parametrize("concluir", [False, True])
def test_cancelar_recusa_execucao_e_conclusao(banco: Banco, concluir: bool) -> None:
    """Não altera jobs já reservados ou concluídos."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    reserva = fila.proximo()
    assert reserva is not None
    if concluir:
        fila.concluir(id_job, reserva.lease_id, [])
    anterior = _visao_job(fila, id_job)
    assert fila.cancelar(id_job) is False
    assert _visao_job(fila, id_job) == anterior


def test_proximo_reserva_job_com_lease(banco: Banco, relogio: Relogio) -> None:
    """A reserva é explícita e não conta uma falha como tentativa."""
    fila = FilaJobs(banco, lease_segundos=60, agora=relogio)
    id_job = fila.submeter(pedido())
    reserva = _reservar(fila)
    assert reserva == JobRecord(
        id=id_job, tipo="consulta_cnj", cnj=pedido().cnj, criado_por=pedido().criado_por,
        criado_em=MOMENTO, estado=EstadoExecucao.EM_EXECUCAO, tentativas=0,
        lease_id=reserva.lease_id, lease_expira_em=MOMENTO + timedelta(seconds=60), erro=None,
    )
    with pytest.raises(FrozenInstanceError):
        setattr(reserva, "tentativas", 10)
    assert _visao_job(fila, id_job).iniciado_em == MOMENTO
    assert fila.proximo() is None


def test_proximo_respeita_criacao_e_desempata_por_insercao(banco: Banco) -> None:
    """O instante de criação define FIFO com desempate estável."""
    fila = FilaJobs(banco)
    tardio = fila.submeter(replace(pedido(1), criado_em=MOMENTO + timedelta(seconds=1)))
    primeiro = fila.submeter(pedido(2))
    segundo = fila.submeter(pedido(3))
    assert [_reservar(fila).id for _ in range(3)] == [primeiro, segundo, tardio]
    assert fila.proximo() is None


def test_lease_expirado_e_retomado_no_limite(banco: Banco, relogio: Relogio) -> None:
    """Reserva ativa é respeitada até o instante exato da expiração."""
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(pedido())
    fila.proximo()
    relogio.avancar(59)
    assert fila.proximo() is None
    relogio.avancar(1)
    retomado = _reservar(fila)
    assert retomado.id == id_job
    assert retomado.lease_expira_em == MOMENTO + timedelta(seconds=120)
    assert retomado.tentativas == 0
    assert _visao_job(fila, id_job).iniciado_em == MOMENTO


def test_expirar_leases_retorna_contagem_e_preserva_nao_expirados(banco: Banco, relogio: Relogio) -> None:
    """A recuperação limpa somente o lease vencido e não perde o job."""
    fila = FilaJobs(banco, agora=relogio)
    vencido = fila.submeter(pedido(1))
    ativo = fila.submeter(pedido(2))
    fila.proximo()
    relogio.avancar(30)
    fila.proximo()
    relogio.avancar(30)
    assert fila.expirar_leases() == 1
    assert fila.expirar_leases() == 0
    assert _visao_job(fila, vencido).estado is EstadoExecucao.PENDENTE
    assert _visao_job(fila, ativo).estado is EstadoExecucao.EM_EXECUCAO
    assert banco._conexao.execute("SELECT lease_expira_em FROM jobs WHERE id = ?", (vencido,)).fetchone()[0] is None
    assert _reservar(fila).id == vencido


def test_datas_com_fusos_distintos_sao_comparadas_em_utc(banco: Banco) -> None:
    """A ordenação textual não confunde offsets com instantes distintos."""
    relogio = Relogio(MOMENTO.astimezone(timezone(timedelta(hours=-3))))
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(replace(pedido(), criado_em=relogio()))
    fila.proximo()
    relogio.instante = MOMENTO + timedelta(seconds=59)
    assert fila.proximo() is None
    relogio.avancar(1)
    assert fila.expirar_leases() == 1
    assert _reservar(fila).id == id_job


def test_falhas_esgotam_tentativas_sem_sumir(banco: Banco, relogio: Relogio) -> None:
    """Duas falhas reabrem a fila e a terceira preserva a falha terminal."""
    fila = FilaJobs(banco, max_tentativas=3, agora=relogio)
    id_job = fila.submeter(pedido())
    for numero in range(1, 4):
        reserva = _reservar(fila)
        assert reserva.id == id_job
        relogio.avancar(1)
        fila.falhar(id_job, reserva.lease_id, f"falha fictícia {numero}")
        visao = _visao_job(fila, id_job)
        assert visao.tentativas == numero
        assert visao.erro == f"falha fictícia {numero}"
        assert visao.estado is (EstadoExecucao.PENDENTE if numero < 3 else EstadoExecucao.FALHOU)
        assert visao.concluido_em == (None if numero < 3 else relogio())
        assert banco._conexao.execute("SELECT lease_expira_em FROM jobs WHERE id = ?", (id_job,)).fetchone()[0] is None
    assert fila.proximo() is None


def test_falha_pode_reenfileirar_mesmo_com_outro_pendente(banco: Banco) -> None:
    """Uma nova submissão durante a execução não impede a retomada antiga."""
    fila = FilaJobs(banco)
    antigo = fila.submeter(pedido())
    reserva = fila.proximo()
    assert reserva is not None
    novo = fila.submeter(pedido())
    fila.falhar(antigo, reserva.lease_id, "falha fictícia")
    assert antigo != novo
    assert _visao_job(fila, antigo).estado is EstadoExecucao.PENDENTE
    assert _visao_job(fila, novo).estado is EstadoExecucao.PENDENTE


def test_concluir_preserva_resultados_observacoes_e_cobertura(banco: Banco, relogio: Relogio) -> None:
    """O JSON mantém cobertura, acentos, hashes e toda a proveniência."""
    fila = FilaJobs(banco, agora=relogio)
    id_job = fila.submeter(pedido())
    reserva = fila.proximo()
    assert reserva is not None
    obs = observacao()
    resultados = [
        ResultadoFonte("fonte_ficticia", EstadoCobertura.COMPLETO_NO_ESCOPO, resumo={"nota": "ação"}, observacoes=(obs,)),
        ResultadoFonte("fonte_quebrada", EstadoCobertura.INDISPONIVEL, erro="falha fictícia"),
    ]
    relogio.avancar(10)
    fila.concluir(id_job, reserva.lease_id, resultados)
    visao = _visao_job(fila, id_job)
    assert visao.estado is EstadoExecucao.CONCLUIDA
    assert visao.resultados == tuple(resultados)
    assert visao.resultados[0].observacoes[0].proveniencia.atualizacao_origem_em == MOMENTO - timedelta(days=1)
    assert visao.cobertura_resumida is EstadoCobertura.PARCIAL
    assert visao.concluido_em == relogio()
    assert "ação" in banco._conexao.execute("SELECT resultados_json FROM jobs WHERE id = ?", (id_job,)).fetchone()[0]
    assert fila.proximo() is None


def test_round_trip_preserva_datas_opcionais_ausentes(banco: Banco) -> None:
    """Não fabrica atualização da origem quando ela não foi observada."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    reserva = fila.proximo()
    assert reserva is not None
    obs = replace(observacao(), proveniencia=Proveniencia("fonte_ficticia", MOMENTO, "teste-1"))
    resultado = ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(obs,))
    fila.concluir(id_job, reserva.lease_id, [resultado])
    assert _visao_job(fila, id_job).resultados == (resultado,)


def test_conclusao_vazia_e_nao_verificado(banco: Banco) -> None:
    """Ausência de fontes não vira confirmação de inexistência."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    reserva = fila.proximo()
    assert reserva is not None
    fila.concluir(id_job, reserva.lease_id, [])
    assert _visao_job(fila, id_job).resultados == ()
    assert _visao_job(fila, id_job).cobertura_resumida is EstadoCobertura.NAO_VERIFICADO


def test_sucesso_apos_falha_limpa_erro_ativo(banco: Banco) -> None:
    """A falha anterior não deixa o sucesso com erro corrente."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    primeira = fila.proximo()
    assert primeira is not None
    fila.falhar(id_job, primeira.lease_id, "falha transitória fictícia")
    segunda = _reservar(fila)
    assert segunda.erro == "falha transitória fictícia"
    fila.concluir(id_job, segunda.lease_id, [])
    assert _visao_job(fila, id_job).erro is None
    assert _visao_job(fila, id_job).tentativas == 1


def test_reabrir_banco_preserva_jobs_e_resultados(banco: Banco, tmp_path: Path) -> None:
    """Encerrar a conexão não apaga o trabalho nem a proveniência."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    resultado = ResultadoFonte("fonte_ficticia", EstadoCobertura.PARCIAL, observacoes=(observacao(),))
    reserva = fila.proximo()
    assert reserva is not None
    fila.concluir(id_job, reserva.lease_id, [resultado])
    banco.fechar()
    with Banco(tmp_path / "jobs.sqlite3") as reaberto:
        visao = FilaJobs(reaberto).obter(id_job)
        assert visao is not None
        assert visao.estado is EstadoExecucao.CONCLUIDA
        assert visao.resultados == (resultado,)


def test_json_corrompido_nao_vira_resultado_vazio(banco: Banco) -> None:
    """Corrupção de persistência é erro, nunca ausência de observações."""
    fila = FilaJobs(banco)
    id_job = fila.submeter(pedido())
    banco._conexao.execute("UPDATE jobs SET resultados_json = ? WHERE id = ?", ("{inválido", id_job))
    with pytest.raises(json.JSONDecodeError):
        _visao_job(fila, id_job)


@pytest.mark.parametrize("metodo", ["concluir", "falhar"])
def test_atualizar_id_ausente_e_erro(banco: Banco, metodo: str) -> None:
    """Não relata sucesso em atualização de um id inexistente."""
    fila = FilaJobs(banco)
    with pytest.raises(KeyError):
        if metodo == "concluir":
            fila.concluir("id_ficticio_ausente", "lease_ficticio", [])
        else:
            fila.falhar("id_ficticio_ausente", "lease_ficticio", "falha fictícia")


@pytest.mark.parametrize("max_tentativas,lease_segundos", [(0, 60), (-1, 60), (3, 0), (3, -1)])
def test_parametros_invalidos_nao_criam_fila_sem_limite(banco: Banco, max_tentativas: int, lease_segundos: int) -> None:
    """Configuração inválida é rejeitada antes de consumir jobs."""
    with pytest.raises(ValueError):
        FilaJobs(banco, max_tentativas=max_tentativas, lease_segundos=lease_segundos)


def test_data_ingenua_do_pedido_e_rejeitada(banco: Banco) -> None:
    """A fila não adivinha timezone de criação."""
    fila = FilaJobs(banco)
    with pytest.raises(ValueError, match="timezone"):
        fila.submeter(replace(pedido(), criado_em=MOMENTO.replace(tzinfo=None)))


def test_relogio_ingenuo_e_rejeitado(banco: Banco) -> None:
    """Um lease nunca é calculado com fuso presumido."""
    fila = FilaJobs(banco, agora=Relogio(MOMENTO.replace(tzinfo=None)))
    fila.submeter(pedido())
    with pytest.raises(ValueError, match="timezone"):
        fila.proximo()


def test_submissoes_concorrentes_sao_idempotentes(banco: Banco, tmp_path: Path) -> None:
    """Conexões independentes não criam dois pendentes na mesma corrida."""
    barreira = Barrier(2)

    def submeter_em_conexao() -> str:
        """Disputa a mesma identidade em uma conexão local própria."""
        with Banco(tmp_path / "jobs.sqlite3") as conexao:
            barreira.wait(timeout=5)
            return FilaJobs(conexao).submeter(pedido())

    with ThreadPoolExecutor(max_workers=2) as executor:
        futuros = [executor.submit(submeter_em_conexao) for _ in range(2)]
        ids = [futuro.result(timeout=10) for futuro in futuros]
    assert ids[0] == ids[1]
    assert banco._conexao.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_reservas_concorrentes_nao_repetem_job(banco: Banco, tmp_path: Path) -> None:
    """Somente um consumidor recebe um lease ainda não expirado."""
    fila = FilaJobs(banco, agora=Relogio())
    id_job = fila.submeter(pedido())
    barreira = Barrier(2)

    def reservar_em_conexao() -> JobRecord | None:
        """Disputa o mesmo job com transação e relógio independentes."""
        with Banco(tmp_path / "jobs.sqlite3") as conexao:
            barreira.wait(timeout=5)
            return FilaJobs(conexao, agora=Relogio()).proximo()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futuros = [executor.submit(reservar_em_conexao) for _ in range(2)]
        reservas = [futuro.result(timeout=10) for futuro in futuros]
    assert [reserva.id for reserva in reservas if reserva is not None] == [id_job]
    assert reservas.count(None) == 1
