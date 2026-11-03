"""Primitivas offline de assinatura e preparação de webhooks."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

from .modelos import Evento, para_dict

_FORMATO_ASSINATURA: re.Pattern[str] = re.compile(r"t=(-?[0-9]+),v1=([0-9a-f]{64})")


def assinar(chave_secreta: bytes | str, corpo: bytes, timestamp: int | None = None) -> str:
    """Assina o timestamp e os bytes exatos do corpo com HMAC-SHA256."""
    instante = int(time.time()) if timestamp is None else timestamp
    chave = chave_secreta.encode("utf-8") if isinstance(chave_secreta, str) else chave_secreta
    mensagem = str(instante).encode("ascii") + b"." + corpo
    assinatura = hmac.new(chave, mensagem, hashlib.sha256).hexdigest()
    return f"t={instante},v1={assinatura}"


def verificar(
    chave_secreta: bytes | str,
    corpo: bytes,
    header: str,
    tolerancia_segundos: int = 300,
    agora: int | None = None,
) -> tuple[bool, str]:
    """Verifica sintaxe, janela antirreplay e assinatura em tempo constante."""
    campos = _FORMATO_ASSINATURA.fullmatch(header)
    if campos is None:
        return False, "header malformado"
    try:
        timestamp = int(campos.group(1))
    except ValueError:
        return False, "header malformado"
    instante = int(time.time()) if agora is None else agora
    if abs(instante - timestamp) > tolerancia_segundos:
        return False, "timestamp fora da janela"
    esperada = assinar(chave_secreta, corpo, timestamp).split(",v1=", 1)[1]
    if not hmac.compare_digest(esperada, campos.group(2)):
        return False, "assinatura não confere"
    return True, "ok"


def validar_destino(url: str) -> tuple[bool, str]:
    """Valida o destino com a guarda mínima offline.

    A resolução DNS para IP privado só pode ser verificada em runtime real
    (homologação), inclusive contra mudanças de resolução.
    """
    if url.partition(":")[0] != "https":
        return False, "esquema deve ser https"
    if "\\" in url or any(caractere.isspace() or ord(caractere) < 32 or ord(caractere) == 127 for caractere in url):
        return False, "URL malformada"
    try:
        destino = urlsplit(url)
    except ValueError:
        return False, "URL malformada"
    if "@" in destino.netloc:
        return False, "credenciais na URL não são permitidas"
    if "#" in url:
        return False, "fragmento não é permitido"
    hostname = (destino.hostname or "").rstrip(".")
    if not hostname:
        return False, "hostname vazio"
    if hostname == "localhost":
        return False, "localhost não é permitido"
    if destino.netloc.startswith("["):
        sufixo = destino.netloc.partition("]")[2]
        if sufixo and not sufixo.startswith(":"):
            return False, "URL malformada"
    try:
        porta = destino.port
    except ValueError:
        return False, "porta deve ser 443"
    if destino.netloc.endswith(":") or porta not in (None, 443):
        return False, "porta deve ser 443"
    try:
        endereco = ipaddress.ip_address(hostname)
    except ValueError:
        return True, "ok"
    if (
        endereco.is_private
        or endereco.is_loopback
        or endereco.is_link_local
        or endereco.is_reserved
        or endereco.is_multicast
        or endereco.is_unspecified
    ):
        return False, "IP não público não é permitido"
    return True, "ok"


def montar_envio(
    destino_url: str,
    evento: Evento,
    chave_secreta: bytes | str,
    agora: int | None = None,
) -> dict[str, Any]:
    """Prepara corpo e cabeçalhos assinados sem transmitir nem resolver DNS."""
    valido, motivo = validar_destino(destino_url)
    if not valido:
        raise ValueError(motivo)
    corpo = json.dumps(
        para_dict(evento), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return {
        "url": destino_url,
        "corpo": corpo,
        "cabecalhos": {
            "Content-Type": "application/json",
            "X-Api-Juridica-Evento-Id": evento.id,
            "X-Api-Juridica-Assinatura": assinar(chave_secreta, corpo, timestamp=agora),
        },
    }
