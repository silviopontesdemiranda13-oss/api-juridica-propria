"""Extração pura de chaves de autenticação dos cabeçalhos HTTP."""
from __future__ import annotations


def _token_valido(token: str) -> bool:
    """Valida tamanho e ausência de espaços ou controles no token."""
    return 8 <= len(token) <= 512 and not any(
        caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127
        for caractere in token
    )


def extrair_chave(
    cabecalho_authorization: str | None,
    cabecalho_x_api_key: str | None,
) -> str | None:
    """Extrai uma chave; cabeçalho inválido ou ambíguo falha fechado."""
    chave_authorization: str | None = None
    if cabecalho_authorization is not None:
        esquema, separador, token = cabecalho_authorization.partition(" ")
        if esquema.lower() != "bearer" or not separador:
            return None
        token = token.lstrip(" ")
        if not _token_valido(token):
            return None
        chave_authorization = token
    if cabecalho_x_api_key is not None and not _token_valido(cabecalho_x_api_key):
        return None
    if chave_authorization is not None and cabecalho_x_api_key is not None:
        if chave_authorization != cabecalho_x_api_key:
            return None
    return chave_authorization if chave_authorization is not None else cabecalho_x_api_key
