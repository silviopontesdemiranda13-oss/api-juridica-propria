"""Validação e representação de números CNJ (Resolução CNJ 65/2008).

Regras centrais:
- o token literal é preservado como veio da fonte;
- apenas os dois formatos oficiais são aceitos (formatado com pontuação ou
  20 dígitos); nada de "consertar" entradas malformadas removendo pontuação;
- dígito verificador inválido é rejeitado com motivo — DV correto não é
  prova de existência do processo, apenas de formato consistente.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_PADRAO_FORMATADO = re.compile(r"^([0-9]{7})-([0-9]{2})\.([0-9]{4})\.([0-9])\.([0-9]{2})\.([0-9]{4})$")
_PADRAO_SO_DIGITOS = re.compile(r"^[0-9]{20}$")


def _so_digitos_ascii(valor: str) -> bool:
    """O identificador CNJ é ASCII; dígitos Unicode (ex.: arábico-indianos) não valem."""
    return valor.isascii() and valor.isdigit()

SEGMENTOS: dict[str, str] = {
    "1": "Supremo Tribunal Federal",
    "2": "Conselho Nacional de Justiça",
    "3": "Superior Tribunal de Justiça",
    "4": "Justiça Federal",
    "5": "Justiça do Trabalho",
    "6": "Justiça Eleitoral",
    "7": "Justiça Militar da União",
    "8": "Justiça Estadual",
    "9": "Justiça Militar Estadual",
}


class CnjInvalido(ValueError):
    """Número CNJ rejeitado; ``motivo`` explica a causa e ``literal`` preserva o token."""

    def __init__(self, literal: object, motivo: str) -> None:
        super().__init__(f"CNJ inválido ({motivo}): {literal!r}")
        self.literal = literal
        self.motivo = motivo


def digito_verificador_esperado(digitos: str) -> str:
    """DV conforme Resolução CNJ 65/2008: ``98 - (corpo * 100 mod 97)``.

    ``digitos`` deve ter 20 posições; as posições 7–8 (o DV informado) não
    entram no corpo do cálculo.
    """
    if len(digitos) != 20 or not _so_digitos_ascii(digitos):
        raise CnjInvalido(digitos, "esperado texto com 20 dígitos")
    corpo = digitos[:7] + digitos[9:]
    resto = (int(corpo) * 100) % 97
    return f"{98 - resto:02d}"


@dataclass(frozen=True)
class Cnj:
    """Número de processo unificado válido, com o literal de origem preservado."""

    literal: str
    normalizado: str

    def __post_init__(self) -> None:
        if len(self.normalizado) != 20 or not _so_digitos_ascii(self.normalizado):
            raise CnjInvalido(self.literal, "normalizado deve ter exatamente 20 dígitos ASCII")

    @property
    def numero(self) -> str:
        return self.normalizado[0:7]

    @property
    def dv(self) -> str:
        return self.normalizado[7:9]

    @property
    def ano(self) -> str:
        return self.normalizado[9:13]

    @property
    def segmento(self) -> str:
        return self.normalizado[13]

    @property
    def tribunal(self) -> str:
        return self.normalizado[14:16]

    @property
    def origem(self) -> str:
        return self.normalizado[16:20]

    @property
    def formatado(self) -> str:
        n = self.normalizado
        return f"{n[0:7]}-{n[7:9]}.{n[9:13]}.{n[13]}.{n[14:16]}.{n[16:20]}"

    @property
    def segmento_nome(self) -> str | None:
        return SEGMENTOS.get(self.segmento)

    def __eq__(self, other: object) -> bool:
        """Identidade é o número (normalizado), não a forma textual recebida."""
        if not isinstance(other, Cnj):
            return NotImplemented
        return self.normalizado == other.normalizado

    def __hash__(self) -> int:
        return hash(self.normalizado)

    def __str__(self) -> str:
        return self.formatado


def validar(valor: str) -> Cnj:
    """Valida um token CNJ exato (formatado ou 20 dígitos) e devolve o ``Cnj``.

    Não remove pontuação para "salvar" entradas malformadas: o token deve
    corresponder a um dos dois formatos oficiais. Espaços apenas nas bordas
    são tolerados (fazem parte do transporte, não do token).
    """
    if not isinstance(valor, str):
        raise CnjInvalido(valor, "esperado texto")
    token = valor.strip()
    casamento = _PADRAO_FORMATADO.match(token)
    if casamento:
        digitos = "".join(casamento.groups())
    elif _PADRAO_SO_DIGITOS.match(token):
        digitos = token
    else:
        raise CnjInvalido(valor, "formato deve ser NNNNNNN-DD.AAAA.J.TR.OOOO ou 20 dígitos")
    if digito_verificador_esperado(digitos) != digitos[7:9]:
        raise CnjInvalido(valor, "dígito verificador inválido")
    return Cnj(literal=token, normalizado=digitos)
