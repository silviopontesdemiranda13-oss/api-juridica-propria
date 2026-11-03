"""DJEN: publicações na janela consultada, NÃO autos completos nem todos os movimentos."""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from urllib.parse import urlencode

from ..cnj import CnjInvalido, validar as validar_cnj
from ..estados import EstadoCobertura
from ..modelos import Observacao, Proveniencia, ResultadoFonte, agora_utc
from .base import AdaptadorFonte, Transporte, resultado_indisponivel

logger = logging.getLogger(__name__)

_PARAMETROS: dict[str, str] = {
    "numero_processo": "numeroProcesso",
    "numero_oab": "numeroOab",
    "uf_oab": "ufOab",
    "nome_advogado": "nomeAdvogado",
    "nome_parte": "nomeParte",
    "inicio": "dataDisponibilizacaoInicio",
    "fim": "dataDisponibilizacaoFim",
}
_CHAVES_LISTA: tuple[str, ...] = ("conteudo", "comunicacoes", "data", "itens")
_ERRO_ESTRUTURA: str = "estrutura de resposta não reconhecida (contrato DJEN não homologado)"


@dataclass(frozen=True)
class FiltrosDjen:
    """Critérios literais e janela obrigatória de disponibilização de publicações."""

    inicio: date
    fim: date
    numero_processo: str | None = None
    numero_oab: str | None = None
    uf_oab: str | None = None
    nome_advogado: str | None = None
    nome_parte: str | None = None

    def validar(self) -> None:
        """Recusa consultas sem critério, janela invertida ou UF malformada."""
        criterios = (self.numero_processo, self.numero_oab, self.nome_advogado, self.nome_parte)
        if not any(criterio is not None and criterio.strip() for criterio in criterios):
            raise ValueError("ao menos um filtro de processo, OAB, advogado ou parte é obrigatório")
        if self.inicio > self.fim:
            raise ValueError("janela inválida: início deve ser anterior ou igual ao fim")
        if self.uf_oab is not None and re.fullmatch(r"[A-Z]{2}", self.uf_oab) is None:
            raise ValueError("uf_oab deve conter duas letras maiúsculas (UF)")

    def para_dict(self) -> dict[str, str | None]:
        """Serializa filtros sem alterar literais, usando datas ISO na proveniência."""
        return {
            "numero_processo": self.numero_processo,
            "numero_oab": self.numero_oab,
            "uf_oab": self.uf_oab,
            "nome_advogado": self.nome_advogado,
            "nome_parte": self.nome_parte,
            "inicio": self.inicio.isoformat(),
            "fim": self.fim.isoformat(),
        }


def _identidade_publicacao(item: dict[str, Any], filtros: FiltrosDjen) -> tuple[str | None, str | None]:
    """Decide a identidade da publicação; nunca repara nem inventa número.

    Prioriza o campo do contrato PCP (``numero_processo``); aceita também
    ``numeroProcesso``. Número válido de processo DIVERSO do filtro é
    divergência, não atribuição. Item sem número próprio só herda a
    identidade quando a própria consulta é processual; em consulta nominal,
    fica ``sem_identidade`` — observação sem processo não é armazenada.
    """
    literal = None
    for chave in ("numero_processo", "numeroProcesso"):
        if item.get(chave) is not None:
            literal = item[chave]
            break
    filtro = filtros.numero_processo
    if filtro is not None:
        # mesmo critério da montagem da query: só espaços não é filtro
        filtro = filtro.strip() or None
    if literal is None:
        if filtro:
            try:
                return validar_cnj(filtro).normalizado, None
            except CnjInvalido:
                return None, "invalidos"
        return None, "sem_identidade"
    try:
        normalizado = validar_cnj(literal).normalizado
    except CnjInvalido:
        return None, "invalidos"
    if filtro:
        try:
            esperado = validar_cnj(filtro).normalizado
        except CnjInvalido:
            return None, "invalidos"
        if normalizado != esperado:
            return None, "divergentes"
    return normalizado, None


class AdaptadorDjen(AdaptadorFonte):
    """Lê publicações, não autos completos; o contrato remoto requer homologação."""

    nome: str = "djen"
    versao: str = "0.1.0"

    def __init__(self, transporte: Transporte, base_url: str = "https://comunica.cnj.jus.br") -> None:
        if transporte is None:
            raise TypeError("transporte injetado é obrigatório")
        self.transporte: Transporte = transporte
        self.base_url: str = base_url.rstrip("/")

    def _falha(self, motivo: str) -> ResultadoFonte:
        """Marca a falha explicitamente e mantém a contagem contratual no resumo."""
        resultado = resultado_indisponivel(self.nome, self.versao, motivo)
        return replace(resultado, resumo={**resultado.resumo, "encontrados": 0})

    def consultar_publicacoes(self, filtros: FiltrosDjen) -> ResultadoFonte:
        """Consulta somente a janela declarada, por um transporte fornecido pelo chamador."""
        filtros.validar()
        filtros_dict = filtros.para_dict()
        parametros = {
            parametro: valor
            for campo, parametro in _PARAMETROS.items()
            if (valor := filtros_dict[campo]) is not None and valor.strip()
        }
        url = f"{self.base_url}/api/v1/comunicacao?{urlencode(parametros)}"
        try:
            resposta = self.transporte.requisitar("GET", url, cabecalhos={"Accept": "application/json"})
        except Exception as exc:
            return self._falha(f"falha de transporte ({type(exc).__name__}): {exc}")
        if resposta.status >= 400:
            return self._falha(f"HTTP {resposta.status} na consulta DJEN")
        try:
            dados = json.loads(resposta.corpo)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self._falha("corpo não-JSON na resposta DJEN")
        itens: list[Any] | None = None
        if isinstance(dados, list):
            itens = dados
        elif isinstance(dados, dict):
            for chave in _CHAVES_LISTA:
                if isinstance(dados.get(chave), list):
                    itens = dados[chave]
                    break
        if itens is None or any(not isinstance(item, dict) for item in itens):
            return self._falha(_ERRO_ESTRUTURA)
        observacoes: list[Observacao] = []
        resumo: dict[str, Any] = {"encontrados": 0}
        for item in itens:
            identidade, motivo = _identidade_publicacao(item, filtros)
            if motivo is not None:
                resumo[motivo] = int(resumo.get(motivo, 0)) + 1
                continue
            assert identidade is not None  # ausência de motivo garante identidade
            identificador = item.get("id") or item.get("hash")
            tribunal = item.get("siglaTribunal")
            proveniencia = Proveniencia(
                fonte=self.nome,
                coletado_em=agora_utc(),
                versao_adaptador=self.versao,
                id_externo=str(identificador) if identificador is not None else None,
                tribunal=str(tribunal) if tribunal is not None else None,
                janela_consulta=f"{filtros.inicio.isoformat()}..{filtros.fim.isoformat()}",
                filtros=dict(filtros_dict),
            )
            observacoes.append(Observacao.criar(identidade, "publicacao", item, proveniencia))
        resumo["encontrados"] = len(observacoes)
        if not observacoes:
            resumo["nota"] = "ausência de publicação na janela não significa ausência de movimentação"
        logger.info("Consulta DJEN: %d publicações na janela declarada", len(observacoes))
        return ResultadoFonte(
            fonte=self.nome, estado=EstadoCobertura.COMPLETO_NO_ESCOPO,
            resumo=resumo, observacoes=tuple(observacoes),
        )
