"""Contratos offline de transporte e resultados explícitos de indisponibilidade."""
from __future__ import annotations

import logging
from abc import ABC
from dataclasses import dataclass, field
from typing import Protocol

from ..estados import EstadoCobertura
from ..modelos import ResultadoFonte

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RespostaTransporte:
    """Resposta bruta fornecida exclusivamente por um transporte injetado."""

    status: int
    corpo: bytes
    cabecalhos: dict[str, str] = field(default_factory=dict)


class Transporte(Protocol):
    """Interface de transporte; este pacote não fornece cliente de rede."""

    def requisitar(
        self,
        metodo: str,
        url: str,
        *,
        cabecalhos: dict[str, str] | None = None,
        corpo: bytes | None = None,
    ) -> RespostaTransporte:
        """Executa uma requisição por implementação explicitamente injetada."""
        ...


class FonteIndisponivel(Exception):
    """Falha tipada de transporte ou interpretação de uma fonte."""

    def __init__(self, motivo: str) -> None:
        self.motivo: str = motivo
        super().__init__(motivo)


def resultado_indisponivel(fonte: str, versao: str, motivo: str) -> ResultadoFonte:
    """Registra falha explícita; o chamador deve omitir credenciais do motivo."""
    logger.warning("Fonte %s (%s) indisponível: %s", fonte, versao, motivo)
    return ResultadoFonte(
        fonte=fonte,
        estado=EstadoCobertura.INDISPONIVEL,
        erro=motivo,
        resumo={"versao_adaptador": versao},
    )


class AdaptadorFonte(ABC):
    """Base dos adaptadores, cujas subclasses devem declarar nome e versão.

    Cada fonte define seus próprios métodos de consulta; não há método
    abstrato universal nem transporte de rede implícito.
    """

    nome: str
    versao: str
