"""Consulta de capas DataJud via transporte injetado, com paginação e escopo explícitos."""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from ..cnj import Cnj, CnjInvalido, validar
from ..estados import EstadoCobertura
from ..modelos import Observacao, Proveniencia, ResultadoFonte, agora_utc
from .base import AdaptadorFonte, FonteIndisponivel, Transporte, resultado_indisponivel
from .catalogo import CatalogoTribunais

logger = logging.getLogger(__name__)

_CAMPOS_CAPA: tuple[str, ...] = (
    "numeroProcesso", "grau", "classe", "assuntos", "orgaoJulgador", "sistema",
    "nivelSigilo", "movimentos", "@timestamp", "dataHoraUltimaAtualizacao",
)
_JANELA_ELASTICSEARCH: int = 10000


def _decodificar_pagina(corpo: bytes) -> tuple[int, str, list[dict[str, Any]]]:
    """Exige metadados sãos e lista de hits; distingue falha de vazio válido.

    ``timed_out`` e ``_shards.failed`` são falhas explícitas da busca — nunca
    podem virar "nenhum registro". ``hits.total.relation`` viaja junto: só
    ``eq`` permite declarar completude.
    """
    try:
        dados = json.loads(corpo)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise FonteIndisponivel("corpo não-JSON na resposta DataJud") from exc
    if not isinstance(dados, dict) or not isinstance(dados.get("hits"), dict):
        raise FonteIndisponivel("resposta inesperada: objeto hits ausente ou inválido")
    if dados.get("timed_out") is True:
        raise FonteIndisponivel("busca expirou no Elasticsearch (timed_out=true)")
    shards = dados.get("_shards")
    shards_falhos = shards.get("failed", 0) if isinstance(shards, dict) else 0
    if type(shards_falhos) is not int or shards_falhos < 0:
        raise FonteIndisponivel("resposta inesperada: _shards.failed inválido")
    if shards_falhos:
        raise FonteIndisponivel(
            f"consulta com shard falho ({shards_falhos}); resultado potencialmente incompleto"
        )
    envelope = dados["hits"]
    total = envelope.get("total")
    hits = envelope.get("hits")
    if (
        not isinstance(total, dict)
        or type(total.get("value")) is not int
        or total["value"] < 0
        or total.get("relation") not in ("eq", "gte")
        or not isinstance(hits, list)
        or any(not isinstance(hit, dict) or not isinstance(hit.get("_source"), dict) for hit in hits)
    ):
        raise FonteIndisponivel("resposta inesperada: total ou lista de hits inválidos")
    return total["value"], str(total["relation"]), hits


def _atualizacao_parseavel(valor: object) -> datetime | None:
    """Lê ISO 8601 com fuso; não presume fuso de uma data ingênua."""
    if not isinstance(valor, str):
        return None
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        return None
    if momento.tzinfo is None:
        return None
    return momento.astimezone(timezone.utc)


class AdaptadorDataJud(AdaptadorFonte):
    """Coleta instâncias sem fundir graus e sem declarar completo um recorte."""

    nome: str = "datajud"
    versao: str = "0.1.0"

    def __init__(
        self,
        transporte: Transporte,
        alias: str | None = None,
        catalogo: CatalogoTribunais | None = None,
        limite_pagina: int = 100,
        limite_registros: int = 1000,
        api_key: str | None = None,
        base_url: str = "https://datajud.cnj.jus.br/api-publica",
    ) -> None:
        if transporte is None:
            raise TypeError("transporte injetado é obrigatório")
        if type(limite_pagina) is not int or limite_pagina <= 0:
            raise ValueError("limite_pagina deve ser inteiro positivo")
        if type(limite_registros) is not int or limite_registros <= 0:
            raise ValueError("limite_registros deve ser inteiro positivo")
        self.transporte: Transporte = transporte
        self.alias: str | None = alias
        self.catalogo: CatalogoTribunais = catalogo if catalogo is not None else CatalogoTribunais()
        self.limite_pagina: int = limite_pagina
        self.limite_registros: int = limite_registros
        self.api_key: str | None = api_key
        self.base_url: str = base_url.rstrip("/")

    def _falha(
        self, motivo: str, resumo: dict[str, Any], observacoes: list[Observacao],
    ) -> ResultadoFonte:
        """Preserva coleta anterior e remove a chave antes de registrar a falha."""
        if self.api_key:
            motivo = motivo.replace(self.api_key, "[credencial omitida]")
        resultado = resultado_indisponivel(self.nome, self.versao, motivo)
        return replace(
            resultado, resumo={**resultado.resumo, **resumo}, observacoes=tuple(observacoes),
        )

    def consultar_cnj(self, cnj: Cnj) -> ResultadoFonte:
        """Consulta somente um CNJ, verificando total, limites e páginas efetivas."""
        alias = self.alias if self.alias is not None else self.catalogo.resolver(cnj)
        if not alias:
            return ResultadoFonte(
                fonte=self.nome,
                estado=EstadoCobertura.NAO_VERIFICADO,
                erro="alias do tribunal não homologado no catálogo",
                resumo={"segmento": cnj.segmento, "tribunal": cnj.tribunal},
            )
        resumo: dict[str, Any] = {
            "alias": alias, "total_reportado": None, "coletados": 0,
            "paginas": 0, "divergentes": 0, "invalidos": 0,
        }
        observacoes: list[Observacao] = []
        cabecalhos: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key is not None:
            cabecalhos["Authorization"] = f"APIKey.key {self.api_key}"
        deslocamento = 0
        total: int | None = None
        relacao_total: str | None = None
        aviso: str | None = None
        while total is None or resumo["coletados"] < min(total, self.limite_registros):
            if deslocamento >= _JANELA_ELASTICSEARCH:
                aviso = "janela do Elasticsearch atingida: deslocamento limitado a 10000"
                break
            corpo = json.dumps({
                "query": {"term": {"numeroProcesso": cnj.formatado}},
                "size": self.limite_pagina,
                "from": deslocamento,
                "sort": [{"@timestamp": "asc"}],
            }, ensure_ascii=False).encode("utf-8")
            try:
                resposta = self.transporte.requisitar(
                    "POST", f"{self.base_url}/{alias}/_search", cabecalhos=cabecalhos, corpo=corpo,
                )
            except Exception as exc:
                return self._falha(f"falha de transporte ({type(exc).__name__}): {exc}", resumo, observacoes)
            if resposta.status >= 400:
                return self._falha(f"HTTP {resposta.status} na consulta DataJud", resumo, observacoes)
            try:
                total, relacao, hits = _decodificar_pagina(resposta.corpo)
            except FonteIndisponivel as exc:
                return self._falha(exc.motivo, resumo, observacoes)
            if relacao_total is None or relacao_total == "eq":
                # uma página 'gte' basta para invalidar a completude declarada
                relacao_total = relacao
            resumo["relacao_total"] = relacao_total
            resumo["total_reportado"] = total
            resumo["paginas"] += 1
            restantes = max(0, min(total, self.limite_registros) - resumo["coletados"])
            for hit in hits[:restantes]:
                resumo["coletados"] += 1
                origem = hit["_source"]
                try:
                    numero = validar(origem.get("numeroProcesso"))
                except CnjInvalido:
                    resumo["invalidos"] += 1
                    continue
                if numero.normalizado != cnj.normalizado:
                    resumo["divergentes"] += 1
                    continue
                conteudo = {campo: origem[campo] for campo in _CAMPOS_CAPA if campo in origem}
                conteudo.setdefault("movimentos", [])
                proveniencia = Proveniencia(
                    fonte=self.nome,
                    coletado_em=agora_utc(),
                    versao_adaptador=self.versao,
                    id_externo=str(hit["_id"]) if hit.get("_id") is not None else None,
                    tribunal=alias,
                    grau=str(origem["grau"]) if origem.get("grau") is not None else None,
                    cursor_paginacao=str(deslocamento),
                    atualizacao_origem_em=_atualizacao_parseavel(origem.get("dataHoraUltimaAtualizacao")),
                    filtros={"numeroProcesso": cnj.formatado, "size": self.limite_pagina},
                )
                observacoes.append(Observacao.criar(cnj.normalizado, "capa", conteudo, proveniencia))
            if resumo["coletados"] >= min(total, self.limite_registros):
                break
            if len(hits) < self.limite_pagina:
                aviso = "página curta antes do total reportado; coleta incompleta no escopo"
                break
            deslocamento += self.limite_pagina
        assert total is not None
        if resumo["coletados"] >= total and relacao_total == "eq":
            estado = EstadoCobertura.COMPLETO_NO_ESCOPO
            if total == 0:
                resumo["nota"] = "nenhum registro retornado para o CNJ no escopo consultado"
        else:
            estado = EstadoCobertura.PARCIAL
            if relacao_total != "eq":
                resumo["aviso"] = "total reportado é limite inferior (relation=gte); completude não verificável"
            else:
                resumo["aviso"] = aviso or "limite de registros atingido antes do total reportado"
        logger.info(
            "Consulta DataJud: %d registros, %d páginas, %d divergentes, %d inválidos; cobertura %s",
            resumo["coletados"], resumo["paginas"], resumo["divergentes"], resumo["invalidos"], estado.value,
        )
        return ResultadoFonte(fonte=self.nome, estado=estado, resumo=resumo, observacoes=tuple(observacoes))
