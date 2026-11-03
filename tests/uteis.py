"""Utilitários de teste: CNJs sintéticos válidos (Resolução CNJ 65/2008).

Os números gerados são fictícios e usados apenas offline, em testes; a
construção (sequencial de teste, origem 0001) não corresponde a processo
real conhecido — e nenhum teste sai da máquina.
"""
from __future__ import annotations

from api_juridica.cnj import digito_verificador_esperado


def cnj_sintetico(
    seq: int = 1,
    ano: int = 2026,
    segmento: int = 8,
    tribunal: int = 26,
    origem: int = 1,
) -> str:
    """Gera um CNJ fictício válido, formatado (NNNNNNN-DD.AAAA.J.TR.OOOO)."""
    if not 0 <= seq <= 9_999_999:
        raise ValueError("seq deve caber em 7 dígitos")
    if not 1000 <= ano <= 9999:
        raise ValueError("ano deve ter 4 dígitos")
    if not 1 <= segmento <= 9:
        raise ValueError("segmento deve estar entre 1 e 9")
    if not 0 <= tribunal <= 99:
        raise ValueError("tribunal deve caber em 2 dígitos")
    if not 0 <= origem <= 9999:
        raise ValueError("origem deve caber em 4 dígitos")
    numero = f"{seq:07d}"
    # placeholder "00" ocupa as posições 7–8 (o DV), que ficam fora do corpo
    base20 = f"{numero}00{ano:04d}{segmento:01d}{tribunal:02d}{origem:04d}"
    dv = digito_verificador_esperado(base20)
    return f"{numero}-{dv}.{ano:04d}.{segmento:01d}.{tribunal:02d}.{origem:04d}"


def cnj_com_dv_errado(seq: int = 11) -> str:
    """Gera um CNJ fictício com dígito verificador sabidamente errado."""
    valido = cnj_sintetico(seq=seq)
    dv = valido[8:10]
    errado = "00" if dv != "00" else "01"
    return valido[:8] + errado + valido[10:]
