"""Testes das primitivas de segurança (hash e verificação de chaves)."""
from __future__ import annotations

from api_juridica.seguranca import gerar_chave, hash_chave, verificar_hash


def test_hash_chave_estavel_e_nao_revela_chave():
    chave = gerar_chave()
    h1, h2 = hash_chave(chave), hash_chave(chave)
    assert h1 == h2
    assert len(h1) == 64
    assert chave not in h1
    assert hash_chave(chave + "x") != h1


def test_gerar_chave_unicas_com_prefixo():
    a, b = gerar_chave(), gerar_chave(prefixo="dev_")
    assert a != b
    assert a.startswith("ak_")
    assert b.startswith("dev_")
    assert " " not in a


def test_verificar_hash_confere_e_rejeita():
    chave = gerar_chave()
    assert verificar_hash(chave, hash_chave(chave))
    assert not verificar_hash(chave + "x", hash_chave(chave))
