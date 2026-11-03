"""Outbox ao menos uma vez, sem transporte de rede ou descarte implícitos."""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from api_juridica.fontes.base import Transporte
from api_juridica.modelos import Evento, agora_utc
from api_juridica.store import Banco
from api_juridica.webhooks import montar_envio

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class EntregaResultado:
    """Resultado explícito de uma tentativa, mesmo sem resposta HTTP."""

    sucesso: bool
    status_http: int | None = None
    detalhe: str | None = None


@dataclass(frozen=True)
class ResumoOutbox:
    """Contadores do lote selecionado, incluindo eventos retidos pelo teto."""

    enfileirados: int
    entregues: int
    falhos: int
    retidos: int


def _momento(agora: Callable[[], datetime]) -> datetime:
    """Valida o relógio injetado sem presumir timezone."""
    instante = agora()
    if not isinstance(instante, datetime) or instante.tzinfo is None or instante.utcoffset() is None:
        raise ValueError("Relógio deve devolver datetime com timezone explícito.")
    return instante.astimezone(timezone.utc)


def _destino_do_entregador(entregador: Callable[[Evento], EntregaResultado], evento: Evento) -> str:
    """Lê a rota disponível; string vazia indica destino não informado."""
    destinos = getattr(entregador, "destinos", None)
    if isinstance(destinos, Mapping):
        destino = destinos.get(evento.tipo)
        if isinstance(destino, str):
            return destino
    return ""


def processar(
    banco: Banco,
    entregador: Callable[[Evento], EntregaResultado],
    limite: int = 50,
    max_tentativas: int = 5,
    *,
    agora: Callable[[], datetime] = agora_utc,
) -> ResumoOutbox:
    """Tenta o lote pendente; teto retém eventos e falhas nunca os removem.

    O controle e o histórico são confirmados juntos, depois da entrega.
    Falha antes do commit permite reentrega; o consumidor deduplica pelo id.
    Entregadores genéricos sem rotas registram destino_url vazio, não inventado.
    """
    if type(limite) is not int or limite < 0:
        raise ValueError("limite deve ser inteiro não negativo.")
    if type(max_tentativas) is not int or max_tentativas <= 0:
        raise ValueError("max_tentativas deve ser inteiro positivo.")
    instante = _momento(agora)  # relógio validado ANTES de qualquer entrega
    janela = banco.eventos.pendentes(limite, max_tentativas)
    retidos = banco.eventos.contar_retidos(max_tentativas)
    entregues = falhos = 0
    for evento in janela:
        destino = _destino_do_entregador(entregador, evento)
        try:
            resultado = entregador(evento)
            if not isinstance(resultado, EntregaResultado):
                raise TypeError("entregador deve devolver EntregaResultado")
        except Exception as exc:
            _LOG.exception("Exceção na entrega do evento %s", evento.id)
            resultado = EntregaResultado(False, None, f"exceção: {type(exc).__name__}")
        detalhe = resultado.detalhe
        with banco.transacao():
            linha = banco._conexao.execute(
                "SELECT entregue_em, entregas_tentativas FROM eventos_outbox WHERE id = ?",
                (evento.id,),
            ).fetchone()
            if linha is None:
                raise KeyError(evento.id)
            if linha["entregue_em"] is not None or linha["entregas_tentativas"] >= max_tentativas:
                # entrega redundante de consumidor concorrente: outro dono
                # já confirmou ou o teto manda; nada é registrado nem contado
                _LOG.warning("Tentativa redundante descartada no evento %s", evento.id)
                continue
            tentativa = int(linha["entregas_tentativas"]) + 1
            if resultado.sucesso:
                banco.eventos.marcar_entregue(evento.id, instante)
            else:
                detalhe = detalhe or (
                    f"HTTP {resultado.status_http}" if resultado.status_http is not None
                    else "entrega sem sucesso e sem detalhe informado"
                )
                banco.eventos.registrar_falha(evento.id, detalhe, instante)
            banco.entregas.registrar(
                evento_id=evento.id,
                destino_url=destino,
                status_http=resultado.status_http,
                sucesso=resultado.sucesso,
                tentativa=tentativa,
                detalhe=detalhe,
                em=instante,
            )
        if resultado.sucesso:
            entregues += 1
        else:
            falhos += 1
    return ResumoOutbox(len(janela) + retidos, entregues, falhos, retidos)


class EntregadorWebhook:
    """Prepara assinatura e usa apenas transporte explicitamente injetado."""

    def __init__(
        self,
        transporte: Transporte | None,
        destinos: Mapping[str, str],
        chave_secreta: str | bytes,
        tolerancia_segundos: int = 300,
        *,
        agora: Callable[[], datetime] = agora_utc,
    ) -> None:
        """Guarda rotas e relógio; a tolerância antirreplay cabe ao receptor."""
        if type(tolerancia_segundos) is not int or tolerancia_segundos < 0:
            raise ValueError("tolerancia_segundos deve ser inteiro não negativo.")
        self.transporte: Transporte | None = transporte
        self.destinos: Mapping[str, str] = dict(destinos)
        self.tolerancia_segundos: int = tolerancia_segundos
        self._chave_secreta: str | bytes = chave_secreta
        self._agora: Callable[[], datetime] = agora

    def __call__(self, evento: Evento) -> EntregaResultado:
        """Entrega somente para destino válido, sem tratar erro como sucesso."""
        destino = self.destinos.get(evento.tipo)
        if destino is None:
            return EntregaResultado(False, None, "sem destino configurado para o tipo de evento")
        if self.transporte is None:
            return EntregaResultado(False, None, "transporte não configurado (modo offline)")
        try:
            envio = montar_envio(
                destino, evento, self._chave_secreta,
                agora=int(_momento(self._agora).timestamp()),
            )
        except ValueError as exc:
            _LOG.warning("Envio inválido para o evento %s: %s", evento.id, exc, exc_info=True)
            return EntregaResultado(False, None, str(exc))
        try:
            resposta = self.transporte.requisitar(
                "POST", envio["url"], cabecalhos=envio["cabecalhos"], corpo=envio["corpo"],
            )
        except Exception as exc:
            _LOG.exception("Falha de transporte no evento %s", evento.id)
            return EntregaResultado(False, None, f"{type(exc).__name__}: {exc}")
        sucesso = 200 <= resposta.status <= 299
        return EntregaResultado(sucesso, resposta.status, None if sucesso else f"HTTP {resposta.status}")
