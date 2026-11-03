"""Consumidor offline: falhas de execução e de cobertura são estados distintos."""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import replace
from typing import Literal, Protocol, cast

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.jobs import FilaJobs, JobRecord, LeasePerdido
from api_juridica.modelos import PedidoConsulta, ResultadoFonte, para_dict
from api_juridica.store import Banco

_LOG = logging.getLogger(__name__)


class ExecutorConsultas(Protocol):
    """Contrato de execução injetado, sem criação implícita de fontes ou rede."""

    def executar(self, pedido: PedidoConsulta) -> list[ResultadoFonte]:
        """Consulta o pedido e mantém o estado de cada fonte explícito."""
        ...


def _reintentar(fila: FilaJobs, job: JobRecord, motivo: str) -> None:
    """Registra falha recuperável; reserva perdida é problema do dono novo."""
    try:
        fila.falhar(job.id, job.lease_id, motivo)
    except LeasePerdido:
        _LOG.warning("Job %s: lease perdido antes de registrar a falha; resultado descartado", job.id)
    except KeyError as exc:
        _LOG.warning("Job %s: %s", job.id, exc)


def _texto_seguro(valor: object) -> str:
    """String armazenável: UTF-8 real, sem surrogates; inaceitável vira U+FFFD."""
    return str(valor).encode("utf-8", "replace").decode("utf-8")


def _serializar_agregado(finais: list[ResultadoFonte], candidato: ResultadoFonte) -> None:
    """Reproduz exatamente o que ``concluir`` fará com o resultado acumulado.

    A validação usa o AGREGADO real (mesma profundidade da serialização final,
    sem gap de fronteira), acrescenta margem de envelope para consumidores
    posteriores (resposta HTTP, logs) e exige UTF-8 válido e JSON estrito
    (``allow_nan=False`` — inf/NaN não são JSON e a API os recusa).
    """
    carga: object = para_dict(tuple(finais + [candidato]))
    for _ in range(4):  # margem: envelopes downstream ficam acima disto
        carga = {"envelope": carga}
    json.dumps(carga, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _validar_no_agregado(
    candidato: ResultadoFonte,
    finais: list[ResultadoFonte],
    fonte: object,
    id_job: str,
) -> ResultadoFonte:
    """Garante que o resultado — ou sua degradação — sobrevive ao concluir."""
    degradado = candidato
    try:
        _serializar_agregado(finais, degradado)
        return degradado
    except (TypeError, ValueError, RecursionError) as exc:
        _LOG.exception("Resultado não serializável da fonte %s no job %s", fonte, id_job)
        degradado = replace(
            degradado,
            estado=EstadoCobertura.INDISPONIVEL,
            erro=_texto_seguro(f"resultado não serializável: {type(exc).__name__}: {exc}"),
            resumo={},
            observacoes=(),
        )
    try:
        _serializar_agregado(finais, degradado)
        return degradado
    except (TypeError, ValueError, RecursionError) as exc:
        # improvável por construção (strings sanitizadas e contêineres vazios);
        # descarta o resultado original preservando o diagnóstico da fonte
        _LOG.exception("Degradação ainda não serializável da fonte %s no job %s", fonte, id_job)
        return ResultadoFonte(
            fonte=_texto_seguro(fonte),
            estado=EstadoCobertura.INDISPONIVEL,
            erro=_texto_seguro(f"resultado descartado: não serializável ({type(exc).__name__})"),
            resumo={},
            observacoes=(),
        )


def _processar_job(job: JobRecord, fila: FilaJobs, banco: Banco, executor: ExecutorConsultas) -> None:
    """Executa com isolamento por fonte; erro≠vazio em todas as camadas.

    Persistência é por fonte e idempotente: uma fonte com observações
    inválidas vira INDISPONIVEL documentada, sem apagar a coleta das outras.
    Exceção do executor é falha do job (retentativa); reserva perdida em
    qualquer momento nunca sobrescreve o dono atual.
    """
    pedido = PedidoConsulta(
        tipo=cast(Literal["consulta_cnj", "atualizacao_cnj"], job.tipo),
        cnj=job.cnj, criado_por=job.criado_por, criado_em=job.criado_em,
    )
    try:
        try:
            resultados = executor.executar(pedido)
        except Exception as exc:
            _LOG.exception("Falha na execução do job %s", job.id)
            _reintentar(fila, job, f"{type(exc).__name__}: {exc}")
            return
        finais: list[ResultadoFonte] = []
        for resultado in resultados:
            # valida ANTES de persistir: nada não-representável entra no banco
            candidato = _validar_no_agregado(resultado, finais, resultado.fonte, job.id)
            try:
                with banco.transacao():
                    for obs in candidato.observacoes:
                        banco.observacoes.adicionar(obs)
            except Exception as exc:
                _LOG.exception(
                    "Falha ao persistir observações da fonte %s no job %s", resultado.fonte, job.id
                )
                degradado = replace(
                    candidato,
                    estado=EstadoCobertura.INDISPONIVEL,
                    erro=_texto_seguro(
                        f"falha ao persistir observações: {type(exc).__name__}: {exc}"
                    ),
                    resumo={},
                    observacoes=(),
                )
                candidato = _validar_no_agregado(degradado, finais, resultado.fonte, job.id)
            finais.append(candidato)
        try:
            fila.concluir(job.id, job.lease_id, finais)
        except LeasePerdido:
            _LOG.warning("Job %s: lease perdido antes de concluir; novo dono decide", job.id)
    except Exception as exc:
        _LOG.exception("Falha inesperada no processamento do job %s", job.id)
        _reintentar(fila, job, f"{type(exc).__name__}: {exc}")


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
