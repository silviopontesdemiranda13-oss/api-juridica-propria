"""Consumidor offline: falhas de execução e de cobertura são estados distintos."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Literal, Protocol, cast

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.jobs import FilaJobs, JobRecord
from api_juridica.modelos import PedidoConsulta, ResultadoFonte
from api_juridica.store import Banco

_LOG = logging.getLogger(__name__)


class ExecutorConsultas(Protocol):
    """Contrato de execução injetado, sem criação implícita de fontes ou rede."""

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        """Consulta o pedido e mantém o estado de cada fonte explícito."""
        ...


def _processar_job(job: JobRecord, fila: FilaJobs, banco: Banco, executor: ExecutorConsultas) -> None:
    """Confirma observações e conclusão juntas ou registra uma falha recuperável."""
    pedido = PedidoConsulta(
        tipo=cast(Literal["consulta_cnj", "atualizacao_cnj"], job.tipo),
        cnj=job.cnj, criado_por=job.criado_por, criado_em=job.criado_em,
    )
    try:
        resultados = executor.executar(pedido)
        with banco.transacao():
            for resultado in resultados:
                for obs in resultado.observacoes:
                    banco.observacoes.adicionar(obs)
            fila.concluir(job.id, resultados)
    except Exception as exc:
        _LOG.exception("Falha no processamento do job %s", job.id)
        fila.falhar(job.id, f"{type(exc).__name__}: {exc}")


def rodar_um(fila: FilaJobs, banco: Banco, executor: ExecutorConsultas) -> bool:
    """Recupera leases e processa um job; só fila vazia retorna False."""
    fila.expirar_leases()
    job = fila.proximo()
    if job is None:
        return False
    _processar_job(job, fila, banco, executor)
    return True


def rodar_ciclo(
    fila: FilaJobs,
    banco: Banco,
    executor: ExecutorConsultas,
    max_jobs: int | None = None,
) -> int:
    """Expira leases uma vez e conta processamentos, inclusive retentativas."""
    if max_jobs is not None and (type(max_jobs) is not int or max_jobs < 0):
        raise ValueError("max_jobs deve ser inteiro não negativo ou None.")
    fila.expirar_leases()
    processados = 0
    while max_jobs is None or processados < max_jobs:
        job = fila.proximo()
        if job is None:
            break
        _processar_job(job, fila, banco, executor)
        processados += 1
    return processados


class ExecutorComposto:
    """Isola falhas de fontes, sem confundir fonte indisponível com vazio."""

    def __init__(self, adaptadores: Mapping[str, object]) -> None:
        """Recebe somente adaptadores explicitamente configurados."""
        self._adaptadores: Mapping[str, object] = dict(adaptadores)

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        """Valida o CNJ antes de consultar e mantém um resultado por adaptador."""
        cnj = validar(pedido.cnj)
        resultados: list[ResultadoFonte] = []
        for chave, adaptador in self._adaptadores.items():
            nome = chave
            try:
                nome_declarado = getattr(adaptador, "nome", chave)
                if isinstance(nome_declarado, str) and nome_declarado:
                    nome = nome_declarado
                consultar = getattr(adaptador, "consultar_cnj", None)
                if not callable(consultar):
                    resultados.append(ResultadoFonte(
                        fonte=nome, estado=EstadoCobertura.NAO_VERIFICADO,
                        erro="adaptador não implementa consulta por CNJ",
                    ))
                    continue
                resultado = consultar(cnj)
                if not isinstance(resultado, ResultadoFonte):
                    raise TypeError("adaptador deve devolver ResultadoFonte")
                resultados.append(resultado)
            except Exception as exc:
                _LOG.exception("Exceção não tratada no adaptador %s", nome)
                resultados.append(ResultadoFonte(
                    fonte=nome, estado=EstadoCobertura.INDISPONIVEL,
                    erro=f"exceção não tratada no adaptador: {type(exc).__name__}: {exc}",
                ))
        return resultados
