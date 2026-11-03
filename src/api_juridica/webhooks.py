"""Primitivas offline de assinatura e preparação de webhooks."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import socket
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


def _ip_do_hostname(hostname: str) -> "ipaddress.IPv4Address | ipaddress.IPv6Address | None":
    """Detecta IP literal em forma canônica OU alternativa de parser.

    ``socket.inet_aton`` aceita as formas que clientes HTTP também aceitam:
    decimais (``2130706433``), hexadecimais (``0x7f000001``), octais
    (``0177.0.0.1``) e abreviadas (``127.1``) — todas apontam para loopback.
    """
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.inet_aton(hostname))
    except (OSError, ValueError):
        return None


def validar_destino(url: str) -> tuple[bool, str]:
    """Valida o destino com a guarda mínima offline.

    Nenhum IP literal é aceito — nem público, nem privado, nem em formas
    alternativas de parser. Destinos de webhook devem ser hostnames https; a
    resolução DNS (incluindo rebinding) só pode ser verificada em runtime
    real, na homologação.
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
    if not hostname.isascii():
        return False, "hostname inválido (não-ASCII)"
    if "%" in hostname:
        return False, "hostname inválido (codificação percentual)"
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
    endereco = _ip_do_hostname(hostname)
    if endereco is not None:
        return False, "IP literal não é permitido; use hostname https"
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
