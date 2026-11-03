"""Primitivas de segurança: hashes de chaves e comparação em tempo constante.

Chaves de API nunca são armazenadas em claro — só o hash SHA-256. A
verificação compara hashes com ``hmac.compare_digest`` para não vazar
tempo de execução por caractere.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets


def hash_chave(chave: str) -> str:
    """SHA-256 (hex) de uma chave de API."""
    return hashlib.sha256(chave.encode("utf-8")).hexdigest()


def gerar_chave(prefixo: str = "ak_", entropia_bytes: int = 32) -> str:
    """Gera uma chave de API sintética: prefixo + token url-safe."""
    return f"{prefixo}{secrets.token_urlsafe(entropia_bytes)}"


def verificar_hash(chave_fornecida: str, hash_armazenado: str) -> bool:
    """Compara o hash da chave fornecida com o armazenado, em tempo constante."""
    return hmac.compare_digest(hash_chave(chave_fornecida), hash_armazenado)
