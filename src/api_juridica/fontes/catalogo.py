"""Catálogo local: somente aliases explicitamente homologados podem ser usados."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from ..cnj import Cnj

logger = logging.getLogger(__name__)


class CatalogoTribunais:
    """Carrega aliases verificados sem inventar tribunais nem criar arquivos."""

    def __init__(self, caminho: Path | str | None = None) -> None:
        self.caminho: Path = Path(caminho) if caminho is not None else Path(__file__).with_name("catalogo_datajud.json")
        self.versao: int = 0
        self._entradas: dict[str, dict[str, Any]] = {}
        try:
            texto = self.caminho.read_text(encoding="utf-8")
        except FileNotFoundError:
            logger.warning("Catálogo de tribunais inexistente; nenhum alias homologado: %s", self.caminho)
            return
        try:
            dados = json.loads(texto)
        except json.JSONDecodeError as exc:
            raise ValueError("catálogo de tribunais com JSON inválido") from exc
        if not isinstance(dados, dict) or type(dados.get("versao")) is not int:
            raise ValueError("estrutura de catálogo inválida: versao deve ser inteiro")
        entradas = dados.get("entradas")
        if not isinstance(entradas, dict):
            raise ValueError("estrutura de catálogo inválida: entradas deve ser objeto")
        for chave, entrada in entradas.items():
            if (
                not isinstance(chave, str)
                or not isinstance(entrada, dict)
                or not isinstance(entrada.get("alias"), str)
                or not entrada["alias"]
                or not isinstance(entrada.get("nome"), str)
                or type(entrada.get("verificado")) is not bool
            ):
                raise ValueError("estrutura de catálogo inválida: entrada exige alias, nome e verificado booleano")
        self.versao = dados["versao"]
        self._entradas = entradas

    def resolver(self, cnj: Cnj) -> str | None:
        """Retorna o alias literal apenas quando verificado é exatamente true."""
        entrada = self._entradas.get(f"{cnj.segmento}.{cnj.tribunal}")
        if entrada is not None and entrada["verificado"] is True:
            return entrada["alias"]
        return None
