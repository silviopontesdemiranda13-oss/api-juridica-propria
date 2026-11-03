"""Testes do validador CNJ: formatos exatos, DV e rejeição sem "reparo"."""
from __future__ import annotations

import pytest

from api_juridica.cnj import SEGMENTOS, Cnj, CnjInvalido, digito_verificador_esperado, validar
from uteis import cnj_com_dv_errado, cnj_sintetico


def test_valida_formatado_e_deriva_campos():
    token = cnj_sintetico(seq=1)
    cnj = validar(token)
    assert cnj.literal == token
    assert cnj.normalizado == token.replace("-", "").replace(".", "")
    assert len(cnj.normalizado) == 20
    assert cnj.numero == "0000001"
    assert cnj.ano == "2026"
    assert cnj.segmento == "8"
    assert cnj.tribunal == "26"
    assert cnj.origem == "0001"
    assert cnj.formatado == token
    assert cnj.segmento_nome == "Justiça Estadual"
    assert str(cnj) == token


def test_valida_vinte_digitos_como_forma_equivalente():
    token = cnj_sintetico(seq=2)
    digitos = token.replace("-", "").replace(".", "")
    cnj = validar(digitos)
    assert cnj.normalizado == digitos
    assert cnj == validar(token)
    assert hash(cnj) == hash(validar(token))


def test_rejeita_digito_verificador_invalido():
    errado = cnj_com_dv_errado(seq=3)
    with pytest.raises(CnjInvalido) as exc:
        validar(errado)
    assert "dígito verificador" in exc.value.motivo
    assert exc.value.literal == errado


def test_rejeita_formatos_malformados_sem_tentar_corrigir():
    casos = [
        "123456",
        "0000001-36.2026.8.26.000",  # 19 dígitos
        "0000001 36.2026.8.26.0001",  # espaço no lugar do hífen
        "0000 001-36.2026.8.26.0001",  # espaço interno
        "0000001-36.2026.8.26.0001extra",  # sufixo
        "o000001-36.2026.8.26.0001",  # letra
        "00000013620268260001-errado",
        "",
        "0000001.36.2026.8.26.0001",  # ponto no lugar do hífen
    ]
    for caso in casos:
        with pytest.raises(CnjInvalido):
            validar(caso)


def test_rejeita_nao_string():
    with pytest.raises(CnjInvalido):
        validar(12345678901234567890)  # type: ignore[arg-type]
    with pytest.raises(CnjInvalido):
        validar(None)  # type: ignore[arg-type]


def test_aceita_apenas_espacos_de_borda():
    token = cnj_sintetico(seq=4)
    assert validar(f"  {token} \n").normalizado == validar(token).normalizado


def test_dv_esperado_e_consistente():
    token = cnj_sintetico(seq=5)
    digitos = token.replace("-", "").replace(".", "")
    assert digito_verificador_esperado(digitos) == digitos[7:9]
    with pytest.raises(CnjInvalido):
        digito_verificador_esperado("123")


def test_todos_segmentos_tem_nome():
    for digito in "123456789":
        assert SEGMENTOS[digito]
    assert SEGMENTOS.get("0") is None
    assert validar(cnj_sintetico(seq=6, segmento=5)).segmento_nome == "Justiça do Trabalho"
    assert validar(cnj_sintetico(seq=7, segmento=9)).segmento_nome == "Justiça Militar Estadual"


def test_dataclass_rejeita_normalizado_ruim():
    with pytest.raises(CnjInvalido):
        Cnj(literal="x", normalizado="123")


def test_sintetico_rejeita_parametros_fora_da_faixa():
    with pytest.raises(ValueError):
        cnj_sintetico(seq=-1)
    with pytest.raises(ValueError):
        cnj_sintetico(segmento=0)
    with pytest.raises(ValueError):
        cnj_sintetico(tribunal=100)
    with pytest.raises(ValueError):
        cnj_sintetico(origem=10000)
