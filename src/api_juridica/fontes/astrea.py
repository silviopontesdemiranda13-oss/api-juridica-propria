"""Leitura estrita e local de exportações Astrea, sem inferir números pelo título."""
from __future__ import annotations

import csv
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..cnj import Cnj, CnjInvalido, validar

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EntradaAstrea:
    """Ocorrência válida, mantendo literal, aba e linha da exportação."""

    cnj: Cnj
    literal: str
    linha: int
    aba: str | None


@dataclass(frozen=True)
class EntradaInvalida:
    """Célula recusada explicitamente, sem tentativa de reparar seu conteúdo."""

    literal: str
    linha: int
    motivo: str


@dataclass(frozen=True)
class ExportacaoAstrea:
    """Exportação local; duplicatas são ocorrências distintas, não erros."""

    caminho: str
    aba: str | None
    entradas: tuple[EntradaAstrea, ...]
    invalidas: tuple[EntradaInvalida, ...]

    def vazia(self) -> bool:
        """Indica ausência de entradas válidas, inclusive quando há inválidas."""
        return not self.entradas


def _ler_linhas(
    caminho: Path, aba: str | None, linhas: Iterable[Sequence[object]],
) -> ExportacaoAstrea:
    """Aplica as mesmas regras de cabeçalho e células ao CSV e ao XLSX."""
    iterador = iter(linhas)
    cabecalho = next(iterador, None)
    titulos = [celula.strip() if isinstance(celula, str) else celula for celula in cabecalho] if cabecalho is not None else []
    if "Número" not in titulos:
        raise ValueError("exportação sem coluna Número")
    indice_numero = titulos.index("Número")
    indice_tipo = titulos.index("Tipo") if "Tipo" in titulos else None
    entradas: list[EntradaAstrea] = []
    invalidas: list[EntradaInvalida] = []
    for numero_linha, linha in enumerate(iterador, start=2):
        if indice_tipo is not None:
            tipo = linha[indice_tipo] if indice_tipo < len(linha) else None
            if not isinstance(tipo, str) or tipo.strip() != "Processo":
                continue
        valor = linha[indice_numero] if indice_numero < len(linha) else None
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            continue
        if not isinstance(valor, str):
            invalidas.append(EntradaInvalida(
                literal=str(valor), linha=numero_linha,
                motivo="célula não-texto; número de processo deve estar como texto",
            ))
            continue
        try:
            cnj = validar(valor)
        except CnjInvalido as exc:
            invalidas.append(EntradaInvalida(literal=valor, linha=numero_linha, motivo=exc.motivo))
            continue
        entradas.append(EntradaAstrea(cnj=cnj, literal=valor, linha=numero_linha, aba=aba))
    logger.info("Exportação Astrea lida: %d entradas válidas, %d inválidas", len(entradas), len(invalidas))
    return ExportacaoAstrea(caminho=str(caminho), aba=aba, entradas=tuple(entradas), invalidas=tuple(invalidas))


def ler_exportacao_csv(caminho: Path) -> ExportacaoAstrea:
    """Lê CSV UTF-8 (BOM opcional); estrutura inválida é recusa, nunca ausência."""
    with caminho.open("r", encoding="utf-8-sig", newline="") as arquivo:
        try:
            return _ler_linhas(caminho, None, csv.reader(arquivo, strict=True))
        except csv.Error as exc:
            raise ValueError(f"estrutura CSV inválida em {caminho.name}: {exc}") from exc


def ler_exportacao_xlsx(caminho: Path, aba: str | None = None) -> ExportacaoAstrea:
    """Lê somente a aba solicitada ou ativa, fechando a planilha ao terminar."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ImportError("para ler exportações XLSX/XLSM, instale openpyxl") from exc
    livro = load_workbook(caminho, read_only=True, data_only=True)
    try:
        planilha = livro[aba] if aba is not None else livro.active
        if planilha is None:
            raise ValueError("exportação sem aba de dados")
        return _ler_linhas(caminho, planilha.title, planilha.iter_rows(values_only=True))
    finally:
        livro.close()


def ler_exportacao(caminho: Path | str, aba: str | None = None) -> ExportacaoAstrea:
    """Despacha pelo sufixo suportado, sem adivinhar formato pelo conteúdo."""
    caminho = Path(caminho)
    sufixo = caminho.suffix.lower()
    if sufixo == ".csv":
        return ler_exportacao_csv(caminho)
    if sufixo in {".xlsx", ".xlsm"}:
        return ler_exportacao_xlsx(caminho, aba=aba)
    raise ValueError(f"formato de exportação não suportado: {sufixo}")
