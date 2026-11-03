"""Fila SQLite durável com idempotência pendente e leases recuperáveis."""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.modelos import (
    Observacao,
    PedidoConsulta,
    Proveniencia,
    ResultadoFonte,
    VisaoJob,
    agora_utc,
    para_dict,
)
from api_juridica.store import Banco, registrar_migracao

_LOG = logging.getLogger(__name__)

registrar_migracao(2, """
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY NOT NULL,
        tipo TEXT NOT NULL,
        cnj TEXT NOT NULL,
        criado_por TEXT NOT NULL,
        criado_em TEXT NOT NULL,
        iniciado_em TEXT,
        concluido_em TEXT,
        estado TEXT NOT NULL,
        tentativas INTEGER NOT NULL DEFAULT 0,
        lease_expira_em TEXT,
        erro TEXT,
        resultados_json TEXT
    );
    CREATE INDEX jobs_por_estado_criacao ON jobs (estado, criado_em);
    CREATE INDEX jobs_por_identidade ON jobs (tipo, cnj, criado_por, estado);
""")

# Migração 3: coluna do dono do lease. lease_id EXISTE SOMENTE a partir daqui —
# jamais o adicione à migração 2: bancos já criados não reexecutam versões
# aplicadas e uma migração nova é o único caminho de upgrade seguro.
registrar_migracao(3, "ALTER TABLE jobs ADD COLUMN lease_id TEXT;")


class LeasePerdido(Exception):
    """A reserva do job não pertence mais a quem tentou escrever.

    Um consumidor cujo lease expirou (e foi retomado por outro) jamais pode
    sobrescrever o resultado alheio nem reabrir job concluído.
    """

    def __init__(self, id: str) -> None:
        super().__init__(f"lease perdido para o job {id}")
        self.id = id


def _normalizar_data(valor: datetime) -> datetime:
    """Recusa instantes ingênuos e normaliza comparações para UTC."""
    if not isinstance(valor, datetime) or valor.tzinfo is None or valor.utcoffset() is None:
        raise ValueError("Data deve ser datetime com timezone explícito.")
    return valor.astimezone(timezone.utc)


def _data_para_texto(valor: datetime) -> str:
    """Mantém precisão uniforme para ordenação textual no SQLite."""
    return _normalizar_data(valor).isoformat(timespec="microseconds")


def _data_do_texto(valor: str) -> datetime:
    """Recupera um instante sem presumir timezone ausente."""
    return _normalizar_data(datetime.fromisoformat(valor))


def _data_opcional(valor: str | None) -> datetime | None:
    """Preserva a ausência explícita de um instante."""
    return None if valor is None else _data_do_texto(valor)


def _observacao_dos_dados(dados: dict[str, Any]) -> Observacao:
    """Reconstrói os campos armazenados, inclusive toda a proveniência."""
    origem = dados["proveniencia"]
    proveniencia = Proveniencia(
        fonte=origem["fonte"],
        coletado_em=_data_do_texto(origem["coletado_em"]),
        versao_adaptador=origem["versao_adaptador"],
        id_externo=origem["id_externo"],
        tribunal=origem["tribunal"],
        grau=origem["grau"],
        janela_consulta=origem["janela_consulta"],
        cursor_paginacao=origem["cursor_paginacao"],
        atualizacao_origem_em=_data_opcional(origem["atualizacao_origem_em"]),
        filtros=origem["filtros"],
    )
    return Observacao(
        id=dados["id"], cnj=dados["cnj"], tipo=dados["tipo"],
        conteudo=dados["conteudo"], proveniencia=proveniencia,
        hash_conteudo=dados["hash_conteudo"], criado_em=_data_do_texto(dados["criado_em"]),
    )


def _resultados_do_json(texto: str | None) -> tuple[ResultadoFonte, ...]:
    """Lê resultados completos; JSON inválido ou vazio nunca vira lista vazia."""
    if texto is None:
        return ()
    if texto == "":
        raise ValueError("resultados_json vazio em job concluído: corrupção de persistência")
    dados = json.loads(texto)
    if not isinstance(dados, list):
        raise ValueError("Resultados armazenados devem ser uma lista JSON.")
    resultados: list[ResultadoFonte] = []
    for resultado in dados:
        if not isinstance(resultado, dict) or not isinstance(resultado["observacoes"], list):
            raise ValueError("Resultado armazenado deve conter uma lista de observações.")
        resultados.append(ResultadoFonte(
            fonte=resultado["fonte"], estado=EstadoCobertura(resultado["estado"]),
            erro=resultado["erro"], resumo=resultado["resumo"],
            observacoes=tuple(_observacao_dos_dados(obs) for obs in resultado["observacoes"]),
        ))
    return tuple(resultados)


@dataclass(frozen=True)
class JobRecord:
    """Reserva de um job com seu diagnóstico e o prazo do lease."""

    id: str
    tipo: str
    cnj: str
    criado_por: str
    criado_em: datetime
    estado: EstadoExecucao
    tentativas: int
    lease_id: str
    lease_expira_em: datetime | None
    erro: str | None


class FilaJobs:
    """Compartilha a conexão do Banco e serializa submissões e reservas."""

    def __init__(
        self,
        banco: Banco,
        max_tentativas: int = 3,
        lease_segundos: int = 60,
        agora: Callable[[], datetime] = agora_utc,
    ) -> None:
        """Configura limites positivos e um relógio explicitamente injetável."""
        if type(max_tentativas) is not int or max_tentativas <= 0:
            raise ValueError("max_tentativas deve ser inteiro positivo.")
        if type(lease_segundos) is not int or lease_segundos <= 0:
            raise ValueError("lease_segundos deve ser inteiro positivo.")
        self._banco: Banco = banco
        self._conexao: sqlite3.Connection = banco._conexao
        self._max_tentativas: int = max_tentativas
        self._lease_segundos: int = lease_segundos
        self._agora: Callable[[], datetime] = agora

    def submeter(self, pedido: PedidoConsulta) -> str:
        """Reutiliza id de PENDENTE com mesmo tipo, CNJ e ator, sem duplicar."""
        criado_em = _data_para_texto(pedido.criado_em)
        with self._banco.transacao():
            existente = self._conexao.execute(
                """SELECT id FROM jobs WHERE tipo = ? AND cnj = ? AND criado_por = ?
                   AND estado = ? ORDER BY criado_em, rowid LIMIT 1""",
                (pedido.tipo, pedido.cnj, pedido.criado_por, EstadoExecucao.PENDENTE.value),
            ).fetchone()
            if existente is not None:
                return str(existente["id"])
            id_job = uuid4().hex
            self._conexao.execute(
                """INSERT INTO jobs
                   (id, tipo, cnj, criado_por, criado_em, estado, tentativas)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (id_job, pedido.tipo, pedido.cnj, pedido.criado_por, criado_em,
                 EstadoExecucao.PENDENTE.value, 0),
            )
        _LOG.debug("Job submetido: %s", id_job)
        return id_job

    def obter(self, id: str) -> VisaoJob | None:
        """Recupera a visão completa; somente id inexistente retorna None.

        Job concluído sem resultados armazenados é corrupção de persistência:
        erro explícito, nunca resultado vazio silencioso.
        """
        linha = self._conexao.execute("SELECT * FROM jobs WHERE id = ?", (id,)).fetchone()
        if linha is None:
            return None
        if linha["estado"] == EstadoExecucao.CONCLUIDA.value and linha["resultados_json"] is None:
            raise ValueError(f"job {id} concluído sem resultados armazenados: corrupção de persistência")
        return VisaoJob(
            id=linha["id"], tipo=linha["tipo"], cnj=linha["cnj"],
            estado=EstadoExecucao(linha["estado"]), criado_por=linha["criado_por"],
            criado_em=_data_do_texto(linha["criado_em"]),
            iniciado_em=_data_opcional(linha["iniciado_em"]),
            concluido_em=_data_opcional(linha["concluido_em"]),
            tentativas=linha["tentativas"], erro=linha["erro"],
            resultados=_resultados_do_json(linha["resultados_json"]),
        )

    def cancelar(self, id: str) -> bool:
        """Cancela somente PENDENTE, preservando jobs ativos e terminais."""
        cursor = self._conexao.execute(
            """UPDATE jobs SET estado = ?, concluido_em = ?, lease_expira_em = NULL
               WHERE id = ? AND estado = ?""",
            (EstadoExecucao.CANCELADA.value, _data_para_texto(self._agora()),
             id, EstadoExecucao.PENDENTE.value),
        )
        return cursor.rowcount == 1

    def proximo(self) -> JobRecord | None:
        """Reserva atomicamente o mais antigo disponível ou com lease vencido."""
        momento = _normalizar_data(self._agora())
        agora_texto = _data_para_texto(momento)
        lease = momento + timedelta(seconds=self._lease_segundos)
        with self._banco.transacao():
            linha = self._conexao.execute(
                """SELECT * FROM jobs WHERE estado = ? OR
                   (estado = ? AND lease_expira_em <= ?)
                   ORDER BY criado_em, rowid LIMIT 1""",
                (EstadoExecucao.PENDENTE.value, EstadoExecucao.EM_EXECUCAO.value, agora_texto),
            ).fetchone()
            if linha is None:
                return None
            lease_id = uuid4().hex
            self._conexao.execute(
                """UPDATE jobs SET estado = ?, iniciado_em = COALESCE(iniciado_em, ?),
                   lease_expira_em = ?, lease_id = ? WHERE id = ?""",
                (EstadoExecucao.EM_EXECUCAO.value, agora_texto, _data_para_texto(lease), lease_id, linha["id"]),
            )
            reserva = JobRecord(
                id=linha["id"], tipo=linha["tipo"], cnj=linha["cnj"], criado_por=linha["criado_por"],
                criado_em=_data_do_texto(linha["criado_em"]), estado=EstadoExecucao.EM_EXECUCAO,
                tentativas=linha["tentativas"], lease_id=lease_id, lease_expira_em=lease, erro=linha["erro"],
            )
        _LOG.debug("Job reservado: %s", reserva.id)
        return reserva

    def _exigir_reserva(self, id: str, lease_id: str) -> None:
        """Distingue id inexistente de reserva perdida; nunca deixa passar."""
        linha = self._conexao.execute("SELECT id FROM jobs WHERE id = ?", (id,)).fetchone()
        if linha is None:
            raise KeyError(id)
        raise LeasePerdido(id)

    def concluir(self, id: str, lease_id: str, resultados: list[ResultadoFonte]) -> None:
        """Persiste os resultados do dono do lease; reserva obsoleta é recusada."""
        resultados_json = json.dumps(para_dict(tuple(resultados)), ensure_ascii=False)
        cursor = self._conexao.execute(
            """UPDATE jobs SET estado = ?, concluido_em = ?, lease_expira_em = NULL,
               lease_id = NULL, resultados_json = ?, erro = NULL
               WHERE id = ? AND estado = ? AND lease_id = ?""",
            (EstadoExecucao.CONCLUIDA.value, _data_para_texto(self._agora()), resultados_json,
             id, EstadoExecucao.EM_EXECUCAO.value, lease_id),
        )
        if cursor.rowcount == 0:
            self._exigir_reserva(id, lease_id)
        _LOG.debug("Job concluído: %s", id)

    def falhar(self, id: str, lease_id: str, motivo: str) -> None:
        """Conta falha do dono do lease; job alheio ou terminal é intocável."""
        cursor = self._conexao.execute(
            """UPDATE jobs SET tentativas = tentativas + 1,
               estado = CASE WHEN tentativas + 1 < ? THEN ? ELSE ? END,
               concluido_em = CASE WHEN tentativas + 1 < ? THEN NULL ELSE ? END,
               lease_expira_em = NULL, lease_id = NULL, erro = ?
               WHERE id = ? AND estado = ? AND lease_id = ?""",
            (self._max_tentativas, EstadoExecucao.PENDENTE.value, EstadoExecucao.FALHOU.value,
             self._max_tentativas, _data_para_texto(self._agora()), motivo,
             id, EstadoExecucao.EM_EXECUCAO.value, lease_id),
        )
        if cursor.rowcount == 0:
            self._exigir_reserva(id, lease_id)
        _LOG.warning("Falha registrada no job %s: %s", id, motivo)

    def expirar_leases(self) -> int:
        """Reabre leases vencidos, sem contar a recuperação como falha."""
        cursor = self._conexao.execute(
            """UPDATE jobs SET estado = ?, lease_expira_em = NULL
               WHERE estado = ? AND lease_expira_em <= ?""",
            (EstadoExecucao.PENDENTE.value, EstadoExecucao.EM_EXECUCAO.value,
             _data_para_texto(self._agora())),
        )
        if cursor.rowcount:
            _LOG.info("Leases recuperados: %s", cursor.rowcount)
        return cursor.rowcount
