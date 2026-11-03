"""Modelos imutáveis do domínio (compartilhados por todos os módulos).

Convenções:
- datas/horas: ``datetime`` sempre com timezone (UTC); datas ingênuas são
  recusadas — ambiguidade temporal é inaceitável em provência;
- serialização: :func:`para_dict` produz estruturas JSON-prontas;
- ``Parte.origem_documento`` distingue documento exposto pela própria fonte
  judicial de cadastro externo ou inferência — apenas o primeiro vale como
  "confirmado na fonte";
- observações são imutáveis, carregam a própria proveniência completa e um
  hash de conteúdo estável (idempotência na ingestão).
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from .estados import EstadoCobertura, EstadoExecucao, combinar_cobertura

OrigemDocumento = Literal["fonte_judicial", "cadastro_externo", "inferencia"]


def agora_utc() -> datetime:
    """Momento atual com timezone UTC."""
    return datetime.now(timezone.utc)


def json_canonico(valor: Any) -> str:
    """JSON canônico estrito (chaves ordenadas, sem inf/NaN) — base dos hashes."""
    return json.dumps(
        valor, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str
    )


def hash_de_conteudo(cnj: str, tipo: str, conteudo: dict[str, Any]) -> str:
    """Hash estável do conteúdo de uma observação (cnj + tipo + conteúdo)."""
    base = json_canonico({"cnj": cnj, "tipo": tipo, "conteudo": conteudo})
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def para_dict(objeto: Any) -> Any:
    """Converte modelos (dataclasses, enums, datas, tuplas) em estruturas JSON.

    Nota: propriedades calculadas (ex.: ``VisaoJob.cobertura_resumida``) não
    são campos — quem serializa para resposta HTTP deve incluí-las à parte.
    """
    if isinstance(objeto, Enum):
        return objeto.value
    if dataclasses.is_dataclass(objeto) and not isinstance(objeto, type):
        return {f.name: para_dict(getattr(objeto, f.name)) for f in dataclasses.fields(objeto)}
    if isinstance(objeto, dict):
        return {chave: para_dict(valor) for chave, valor in objeto.items()}
    if isinstance(objeto, (list, tuple)):
        return [para_dict(item) for item in objeto]
    if isinstance(objeto, datetime):
        return objeto.isoformat()
    return objeto


@dataclass(frozen=True)
class Proveniencia:
    """De onde, quando e como uma informação foi obtida."""

    fonte: str
    coletado_em: datetime
    versao_adaptador: str
    id_externo: str | None = None
    tribunal: str | None = None
    grau: str | None = None
    janela_consulta: str | None = None
    cursor_paginacao: str | None = None
    atualizacao_origem_em: datetime | None = None
    filtros: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Observacao:
    """Registro imutável coletado de uma fonte autorizada."""

    id: str
    cnj: str  # normalizado (20 dígitos)
    tipo: str  # "capa" | "publicacao" | "parte" | ...
    conteudo: dict[str, Any]
    proveniencia: Proveniencia
    hash_conteudo: str
    criado_em: datetime

    @classmethod
    def criar(
        cls,
        cnj: str,
        tipo: str,
        conteudo: dict[str, Any],
        proveniencia: Proveniencia,
        criado_em: datetime | None = None,
    ) -> "Observacao":
        momento = criado_em or agora_utc()
        return cls(
            id=uuid.uuid4().hex,
            cnj=cnj,
            tipo=tipo,
            conteudo=dict(conteudo),
            proveniencia=proveniencia,
            hash_conteudo=hash_de_conteudo(cnj, tipo, conteudo),
            criado_em=momento,
        )


@dataclass(frozen=True)
class Instancia:
    """Uma instância/grau de tramitação de um processo numa fonte."""

    fonte: str
    tribunal: str | None = None
    grau: str | None = None
    sistema: str | None = None
    id_origem: str | None = None
    primeiro_registro: datetime | None = None


@dataclass(frozen=True)
class Parte:
    """Parte vinculada a um processo, com a origem do documento declarada."""

    nome: str
    polo: str | None = None
    documento: str | None = None
    origem_documento: OrigemDocumento | None = None
    advogados: tuple[str, ...] = ()

    @property
    def documento_confirmado_na_fonte(self) -> bool:
        """Só é confirmação o documento exposto pela própria fonte judicial."""
        return self.documento is not None and self.origem_documento == "fonte_judicial"


@dataclass(frozen=True)
class ResultadoFonte:
    """Resultado de uma fonte para uma consulta, com estado explícito de cobertura."""

    fonte: str
    estado: EstadoCobertura
    erro: str | None = None
    resumo: dict[str, Any] = field(default_factory=dict)
    observacoes: tuple[Observacao, ...] = ()


@dataclass(frozen=True)
class PedidoConsulta:
    """Pedido que entra na fila (job) de consultas/atualizações."""

    tipo: Literal["consulta_cnj", "atualizacao_cnj"]
    cnj: str
    criado_por: str
    criado_em: datetime


@dataclass(frozen=True)
class VisaoJob:
    """Visão serializável do estado de um job e de seus resultados por fonte."""

    id: str
    tipo: str
    cnj: str
    estado: EstadoExecucao
    criado_por: str
    criado_em: datetime
    iniciado_em: datetime | None = None
    concluido_em: datetime | None = None
    tentativas: int = 0
    erro: str | None = None
    resultados: tuple[ResultadoFonte, ...] = ()

    @property
    def cobertura_resumida(self) -> EstadoCobertura:
        return combinar_cobertura(r.estado for r in self.resultados)


@dataclass(frozen=True)
class Evento:
    """Evento de outbox: entregue ao menos uma vez; consumidor deduplica por id."""

    id: str
    tipo: str
    cnj: str | None
    payload: dict[str, Any]
    criado_em: datetime

    @classmethod
    def criar(
        cls,
        tipo: str,
        cnj: str | None = None,
        payload: dict[str, Any] | None = None,
        criado_em: datetime | None = None,
    ) -> "Evento":
        momento = criado_em or agora_utc()
        return cls(id=uuid.uuid4().hex, tipo=tipo, cnj=cnj, payload=dict(payload or {}), criado_em=momento)


ADVERTENCIA_CONFERENCIA = (
    "Presença nesta exportação não comprova situação cadastral atual no Astrea; "
    "ausência não comprova inexistência do processo. Valide o escopo da exportação "
    "(aba, filtros e permissões) antes de qualquer decisão."
)


@dataclass(frozen=True)
class ResultadoConferencia:
    """Resultado de um CNJ esperado diante de uma exportação do Astrea."""

    cnj: str
    status: Literal["cadastrado", "nao_cadastrado_nesta_exportacao"]
    ocorrencias: tuple[int, ...] = ()
    literal: str | None = None


@dataclass(frozen=True)
class RelatorioConferencia:
    """Relatório completo de uma conferência, com o escopo declarado."""

    gerado_em: datetime
    caminho_arquivo: str
    aba: str | None
    escopo: str
    total_esperados: int
    cadastrados: int
    nao_cadastrados: int
    entradas_duplicadas: int
    entradas_invalidas: int
    entradas: tuple[ResultadoConferencia, ...]
    advertencia: str = ADVERTENCIA_CONFERENCIA


@dataclass(frozen=True)
class ChaveApiInfo:
    """Metadados de uma chave de API — a chave plana nunca é armazenada."""

    id: str
    nome: str
    prefixo: str
    hash_sha256: str
    criada_em: datetime
    revogada_em: datetime | None = None

    @property
    def ativa(self) -> bool:
        return self.revogada_em is None


@dataclass(frozen=True)
class RegistroAuditoria:
    """Registro de auditoria de ações da API."""

    id: str
    acao: str
    ator: str
    detalhes: dict[str, Any]
    em: datetime
