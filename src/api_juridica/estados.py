"""Estados explícitos de execução e cobertura por fonte.

Distinguir execução (o que aconteceu com o job) de cobertura (o que cada
fonte conseguiu verificar) evita o erro central do sistema anterior:
tratar falha ou ausência de consulta como "processo não existe".
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable


class EstadoExecucao(str, Enum):
    """Ciclo de vida de um job de consulta/atualização."""

    PENDENTE = "pendente"
    EM_EXECUCAO = "em_execucao"
    CONCLUIDA = "concluida"
    FALHOU = "falhou"
    CANCELADA = "cancelada"


class EstadoCobertura(str, Enum):
    """O que uma fonte conseguiu verificar — nunca confundir com inexistência."""

    NAO_VERIFICADO = "nao_verificado"
    NAO_AUTORIZADO = "nao_autorizado"
    SIGILOSO = "sigiloso_anonimizado"
    INDISPONIVEL = "indisponivel"
    NAO_LOCALIZADO_NO_ESCOPO = "nao_localizado_no_escopo"
    PARCIAL = "parcial"
    COMPLETO_NO_ESCOPO = "completo_no_escopo"


def combinar_cobertura(estados: Iterable[EstadoCobertura]) -> EstadoCobertura:
    """Resume estados por fonte num único estado agregado, sem inflar o achado.

    Regras:
    - vazio → ``NAO_VERIFICADO``;
    - um único estado distinto → ele mesmo;
    - qualquer ``NAO_VERIFICADO`` na mistura → ``NAO_VERIFICADO``;
    - qualquer ``NAO_AUTORIZADO`` → ``NAO_AUTORIZADO``;
    - qualquer outra mistura → ``PARCIAL``.

    O resumo é grosseiro por natureza; os estados por fonte sempre viajam
    junto e são a fonte da verdade.
    """
    unicos = set(estados)
    if not unicos:
        return EstadoCobertura.NAO_VERIFICADO
    if len(unicos) == 1:
        return next(iter(unicos))
    if EstadoCobertura.NAO_VERIFICADO in unicos:
        return EstadoCobertura.NAO_VERIFICADO
    if EstadoCobertura.NAO_AUTORIZADO in unicos:
        return EstadoCobertura.NAO_AUTORIZADO
    return EstadoCobertura.PARCIAL
