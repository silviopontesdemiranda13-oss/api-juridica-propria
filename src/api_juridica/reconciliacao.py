"""Conferência local por CNJ exato, restrita ao escopo da exportação Astrea."""
from __future__ import annotations

from collections.abc import Iterable

from .cnj import Cnj, CnjInvalido, validar
from .fontes.astrea import EntradaAstrea, ExportacaoAstrea
from .modelos import RelatorioConferencia, ResultadoConferencia, agora_utc
from .store import Banco


def conferir(
    exportacao: ExportacaoAstrea, cnjs_esperados: Iterable[str],
) -> RelatorioConferencia:
    """Compara CNJs exatos sem inferir cadastro atual ou existência judicial.

    Recusa exportações sem entradas válidas antes de consumir os esperados.
    Esperados inválidos geram um único erro com todos os literais e motivos;
    esperados válidos mantêm a ordem e as repetições recebidas.
    """
    if exportacao.vazia():
        raise ValueError("exportação sem entradas válidas: recuse comparar com base vazia")

    esperados: list[Cnj] = []
    erros: list[str] = []
    for literal in cnjs_esperados:
        try:
            esperados.append(validar(literal))
        except CnjInvalido as exc:
            erros.append(f"{exc.literal!r}: {exc.motivo}")
    if erros:
        raise ValueError("CNJs esperados inválidos: " + "; ".join(erros))

    indice: dict[str, list[EntradaAstrea]] = {}
    for entrada in exportacao.entradas:
        indice.setdefault(entrada.cnj.normalizado, []).append(entrada)

    resultados: list[ResultadoConferencia] = []
    for cnj in esperados:
        ocorrencias = indice.get(cnj.normalizado, [])
        if ocorrencias:
            resultados.append(ResultadoConferencia(
                cnj=cnj.normalizado,
                status="cadastrado",
                ocorrencias=tuple(sorted(entrada.linha for entrada in ocorrencias)),
                literal=ocorrencias[0].literal,
            ))
        else:
            resultados.append(ResultadoConferencia(
                cnj=cnj.normalizado,
                status="nao_cadastrado_nesta_exportacao",
            ))

    cadastrados = sum(resultado.status == "cadastrado" for resultado in resultados)
    return RelatorioConferencia(
        gerado_em=agora_utc(),
        caminho_arquivo=exportacao.caminho,
        aba=exportacao.aba,
        escopo=f"arquivo={exportacao.caminho}; aba={exportacao.aba or 'ativa'}",
        total_esperados=len(resultados),
        cadastrados=cadastrados,
        nao_cadastrados=len(resultados) - cadastrados,
        entradas_duplicadas=len(exportacao.entradas) - len(indice),
        entradas_invalidas=len(exportacao.invalidas),
        entradas=tuple(resultados),
    )


def conferir_com_banco(exportacao: ExportacaoAstrea, banco: Banco) -> RelatorioConferencia:
    """Confere somente os CNJs conhecidos nas observações e instâncias do banco."""
    return conferir(exportacao, banco.processos.cnjs_conhecidos())


def gerar_resumo_markdown(relatorio: RelatorioConferencia) -> str:
    """Resume resultados e totais, mantendo o escopo e a advertência integral."""
    linhas = [
        "# Conferência de exportação Astrea",
        "",
        f"Gerado em: {relatorio.gerado_em.isoformat()}",
        f"Escopo: {relatorio.escopo}",
        "",
        "| CNJ | Status | Ocorrências |",
        "| --- | --- | --- |",
    ]
    for entrada in relatorio.entradas:
        ocorrencias = ", ".join(str(linha) for linha in entrada.ocorrencias) or "—"
        linhas.append(f"| {entrada.cnj} | {entrada.status} | {ocorrencias} |")
    linhas.extend([
        "",
        (
            f"Totais: esperados: {relatorio.total_esperados}; "
            f"cadastrados: {relatorio.cadastrados}; "
            f"não cadastrados nesta exportação: {relatorio.nao_cadastrados}; "
            f"duplicadas: {relatorio.entradas_duplicadas}; "
            f"inválidas: {relatorio.entradas_invalidas}."
        ),
        "",
        relatorio.advertencia,
    ])
    return "\n".join(linhas) + "\n"
