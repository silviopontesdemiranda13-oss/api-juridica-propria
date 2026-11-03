"""Contratos offline da reconciliação Astrea com CNJs inteiramente sintéticos."""
from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from api_juridica.cnj import validar
from api_juridica.fontes.astrea import ExportacaoAstrea, ler_exportacao
from api_juridica.modelos import (
    ADVERTENCIA_CONFERENCIA,
    Instancia,
    Observacao,
    Proveniencia,
    RelatorioConferencia,
    agora_utc,
    para_dict,
)
from api_juridica.reconciliacao import conferir, conferir_com_banco, gerar_resumo_markdown
from api_juridica.store import Banco
from uteis import cnj_com_dv_errado, cnj_sintetico


def _ler_csv(caminho: Path, linhas: list[list[str]]) -> ExportacaoAstrea:
    """Grava e lê uma exportação fictícia mantendo as linhas originais."""
    with caminho.open("w", encoding="utf-8", newline="") as arquivo:
        csv.writer(arquivo).writerows(linhas)
    return ler_exportacao(caminho)


def test_conferir_csv_compara_cnj_exato_preservando_duplicatas(tmp_path: Path) -> None:
    """O relatório distingue presença, repetição e ausência no arquivo lido."""
    duplicado = validar(cnj_sintetico(seq=1))
    presente = validar(cnj_sintetico(seq=2))
    ausente = validar(cnj_sintetico(seq=1, ano=2025))
    extra = cnj_sintetico(seq=3)
    primeiro_literal = f"  {duplicado.formatado}  "
    exportacao = _ler_csv(tmp_path / "exportacao_ficticia.csv", [
        ["Número"],
        [primeiro_literal],
        [presente.formatado],
        [duplicado.normalizado],
        [extra],
    ])
    esperados = iter([ausente.normalizado, duplicado.normalizado, presente.formatado])
    antes = agora_utc()

    relatorio = conferir(exportacao, esperados)

    assert isinstance(relatorio, RelatorioConferencia)
    assert [entrada.cnj for entrada in relatorio.entradas] == [
        ausente.normalizado, duplicado.normalizado, presente.normalizado,
    ]
    assert [entrada.status for entrada in relatorio.entradas] == [
        "nao_cadastrado_nesta_exportacao", "cadastrado", "cadastrado",
    ]
    assert relatorio.entradas[0].ocorrencias == ()
    assert relatorio.entradas[0].literal is None
    assert relatorio.entradas[1].ocorrencias == (2, 4)
    assert relatorio.entradas[1].literal == primeiro_literal
    assert relatorio.entradas[2].ocorrencias == (3,)
    assert relatorio.entradas[2].literal == presente.formatado
    assert relatorio.total_esperados == 3
    assert relatorio.cadastrados == 2
    assert relatorio.nao_cadastrados == 1
    assert relatorio.entradas_duplicadas == 1
    assert relatorio.entradas_invalidas == 0
    assert relatorio.caminho_arquivo == exportacao.caminho
    assert relatorio.aba is None
    assert relatorio.escopo == f"arquivo={exportacao.caminho}; aba=ativa"
    assert antes <= relatorio.gerado_em <= agora_utc()
    assert len(exportacao.entradas) == 4
    assert [entrada.linha for entrada in exportacao.entradas] == [2, 3, 4, 5]


@pytest.mark.parametrize("linhas", [
    [],
    [["Processo", "número fictício inválido"]],
    [["Caso", cnj_sintetico(seq=4)]],
], ids=["sem-dados", "apenas-invalidas", "apenas-casos"])
@pytest.mark.parametrize("esperados", [
    [],
    [cnj_sintetico(seq=1), cnj_sintetico(seq=2)],
    ["esperado fictício inválido"],
], ids=["sem-esperados", "esperados-validos", "esperado-invalido"])
def test_exportacao_sem_entradas_validas_recusa_comparacao(
    tmp_path: Path, linhas: list[list[str]], esperados: list[str],
) -> None:
    """Uma base vazia falha explicitamente, sem gerar falsas ausências."""
    exportacao = _ler_csv(tmp_path / "base_vazia.csv", [["Tipo", "Número"], *linhas])
    assert exportacao.vazia()
    iterador = iter(esperados)

    with pytest.raises(ValueError) as capturada:
        conferir(exportacao, iterador)

    assert str(capturada.value) == (
        "exportação sem entradas válidas: recuse comparar com base vazia"
    )
    assert list(iterador) == esperados


def test_esperados_invalidos_sao_reunidos_com_literais_e_motivos(tmp_path: Path) -> None:
    """Todos os esperados são validados antes de permitir um relatório."""
    valido = cnj_sintetico(seq=5)
    malformado = f"  {valido.replace('-', '/', 1)}  "
    dv_errado = cnj_com_dv_errado(seq=6)
    exportacao = _ler_csv(tmp_path / "exportacao.csv", [["Número"], [valido]])
    esperados = iter([malformado, valido, dv_errado, cnj_sintetico(seq=7)])

    with pytest.raises(ValueError) as capturada:
        conferir(exportacao, esperados)

    mensagem = str(capturada.value)
    assert repr(malformado) in mensagem
    assert "formato deve ser NNNNNNN-DD.AAAA.J.TR.OOOO ou 20 dígitos" in mensagem
    assert repr(dv_errado) in mensagem
    assert "dígito verificador inválido" in mensagem
    assert mensagem.index(repr(malformado)) < mensagem.index(repr(dv_errado))
    assert list(esperados) == []


def test_tipo_caso_e_mencao_no_titulo_nao_contam_como_cadastro(tmp_path: Path) -> None:
    """Somente Número de Tipo=Processo sustenta presença na exportação."""
    processo, caso, mencao = [cnj_sintetico(seq=seq) for seq in (8, 9, 10)]
    exportacao = _ler_csv(tmp_path / "tipos.csv", [
        ["Tipo", "Número", "Título"],
        ["Processo", processo, mencao],
        ["Caso", caso, "Caso fictício"],
        ["Caso", caso, "Caso fictício repetido"],
        ["Caso", "número fictício inválido", "Não é processo"],
    ])

    relatorio = conferir(exportacao, [processo, caso, mencao])

    assert len(exportacao.entradas) == 1
    assert relatorio.total_esperados == 3
    assert relatorio.cadastrados == 1
    assert relatorio.nao_cadastrados == 2
    assert relatorio.entradas_duplicadas == 0
    assert relatorio.entradas_invalidas == 0
    assert [entrada.status for entrada in relatorio.entradas] == [
        "cadastrado", "nao_cadastrado_nesta_exportacao", "nao_cadastrado_nesta_exportacao",
    ]
    assert [entrada.ocorrencias for entrada in relatorio.entradas] == [(2,), (), ()]


def test_contagens_e_serializacao_incluem_escopo_e_advertencia(tmp_path: Path) -> None:
    """Duplicatas não consultadas e inválidas integram as métricas do arquivo."""
    presente, extra, ausente = [validar(cnj_sintetico(seq=seq)) for seq in (11, 12, 13)]
    exportacao = _ler_csv(tmp_path / "contagens.csv", [
        ["Número"],
        [presente.formatado],
        [presente.normalizado],
        [extra.formatado],
        [extra.normalizado],
        ["número fictício inválido"],
        [cnj_com_dv_errado(seq=14)],
    ])
    aba = "Processos fictícios"
    exportacao = replace(
        exportacao, aba=aba,
        entradas=tuple(replace(entrada, aba=aba) for entrada in exportacao.entradas),
    )

    relatorio = conferir(exportacao, [presente.normalizado, ausente.normalizado])
    dados = para_dict(relatorio)

    assert relatorio.total_esperados == len(relatorio.entradas) == 2
    assert relatorio.cadastrados == sum(
        entrada.status == "cadastrado" for entrada in relatorio.entradas
    ) == 1
    assert relatorio.nao_cadastrados == sum(
        entrada.status == "nao_cadastrado_nesta_exportacao" for entrada in relatorio.entradas
    ) == 1
    assert relatorio.entradas_duplicadas == 2
    assert relatorio.entradas_invalidas == len(exportacao.invalidas) == 2
    assert dados == {
        "gerado_em": relatorio.gerado_em.isoformat(),
        "caminho_arquivo": exportacao.caminho,
        "aba": aba,
        "escopo": f"arquivo={exportacao.caminho}; aba={aba}",
        "total_esperados": 2,
        "cadastrados": 1,
        "nao_cadastrados": 1,
        "entradas_duplicadas": 2,
        "entradas_invalidas": 2,
        "entradas": [
            {
                "cnj": presente.normalizado,
                "status": "cadastrado",
                "ocorrencias": [2, 3],
                "literal": presente.formatado,
            },
            {
                "cnj": ausente.normalizado,
                "status": "nao_cadastrado_nesta_exportacao",
                "ocorrencias": [],
                "literal": None,
            },
        ],
        "advertencia": ADVERTENCIA_CONFERENCIA,
    }
    assert json.loads(json.dumps(dados, ensure_ascii=False)) == dados


def test_esperados_repetidos_permanecem_na_ordem_recebida(tmp_path: Path) -> None:
    """O comparador não deduplica a sequência de CNJs esperados."""
    presente = validar(cnj_sintetico(seq=15))
    ausente = validar(cnj_sintetico(seq=16))
    exportacao = _ler_csv(tmp_path / "esperados.csv", [["Número"], [presente.formatado]])

    relatorio = conferir(exportacao, iter([
        presente.formatado, ausente.normalizado, presente.normalizado, ausente.formatado,
    ]))

    assert [entrada.cnj for entrada in relatorio.entradas] == [
        presente.normalizado, ausente.normalizado, presente.normalizado, ausente.normalizado,
    ]
    assert relatorio.entradas[0] == relatorio.entradas[2]
    assert relatorio.entradas[1] == relatorio.entradas[3]
    assert relatorio.total_esperados == 4
    assert relatorio.cadastrados == relatorio.nao_cadastrados == 2
    assert relatorio.entradas_duplicadas == 0


def test_base_valida_com_esperados_vazios_gera_relatorio_sem_ausencias(tmp_path: Path) -> None:
    """Não confunde ausência de esperados com uma exportação vazia."""
    numero = cnj_sintetico(seq=17)
    exportacao = _ler_csv(tmp_path / "sem_esperados.csv", [["Número"], [numero], [numero]])

    relatorio = conferir(exportacao, iter([]))

    assert relatorio.entradas == ()
    assert relatorio.total_esperados == relatorio.cadastrados == relatorio.nao_cadastrados == 0
    assert relatorio.entradas_duplicadas == 1


def test_linhas_sao_ordenadas_sem_trocar_literal_da_primeira_entrada(tmp_path: Path) -> None:
    """A ordem do modelo não altera as linhas ordenadas nem a escolha do literal."""
    numero = validar(cnj_sintetico(seq=18))
    exportacao = _ler_csv(tmp_path / "ordem.csv", [
        ["Número"], [numero.formatado], [numero.normalizado],
    ])
    exportacao = replace(exportacao, entradas=tuple(reversed(exportacao.entradas)))

    relatorio = conferir(exportacao, [numero.normalizado])

    assert relatorio.entradas[0].ocorrencias == (2, 3)
    assert relatorio.entradas[0].literal == numero.normalizado
    assert relatorio.entradas_duplicadas == 1


def test_conferir_com_banco_usa_apenas_cnjs_de_observacoes_e_instancias(tmp_path: Path) -> None:
    """A união do banco, não todos os números exportados, define os esperados."""
    observado, instanciado, ambos, extra = [
        validar(cnj_sintetico(seq=seq)) for seq in (19, 20, 21, 22)
    ]
    exportacao = _ler_csv(tmp_path / "banco.csv", [
        ["Número"], [observado.formatado], [ambos.formatado], [extra.formatado],
    ])
    momento = agora_utc()
    proveniencia = Proveniencia(
        fonte="fonte_ficticia", coletado_em=momento, versao_adaptador="teste-1",
    )
    with Banco(tmp_path / "base_ficticia.sqlite3") as banco:
        for numero in (ambos, observado):
            banco.observacoes.adicionar(Observacao.criar(
                cnj=numero.normalizado,
                tipo="capa",
                conteudo={"titulo": "Processo fictício"},
                proveniencia=proveniencia,
                criado_em=momento,
            ))
        for numero in (ambos, instanciado):
            banco.processos.registrar_instancia(
                numero.normalizado,
                Instancia(fonte="fonte_ficticia", grau="1", primeiro_registro=momento),
            )
        esperados = banco.processos.cnjs_conhecidos()

        relatorio = conferir_com_banco(exportacao, banco)

        assert banco.processos.cnjs_conhecidos() == esperados
        assert banco.observacoes.contar() == 2

    assert [entrada.cnj for entrada in relatorio.entradas] == esperados == [
        observado.normalizado, instanciado.normalizado, ambos.normalizado,
    ]
    assert relatorio.total_esperados == 3
    assert relatorio.cadastrados == 2
    assert relatorio.nao_cadastrados == 1
    assert [entrada.status for entrada in relatorio.entradas] == [
        "cadastrado", "nao_cadastrado_nesta_exportacao", "cadastrado",
    ]
    assert [entrada.ocorrencias for entrada in relatorio.entradas] == [(2,), (), (3,)]


def test_markdown_exibe_escopo_tabela_totais_e_advertencia_integral(tmp_path: Path) -> None:
    """O resumo mantém o caráter limitado da conferência e todas as ocorrências."""
    presente = validar(cnj_sintetico(seq=23))
    ausente = validar(cnj_sintetico(seq=24))
    exportacao = _ler_csv(tmp_path / "resumo.csv", [
        ["Número"], [presente.formatado], ["número fictício inválido"], [presente.normalizado],
    ])
    relatorio = conferir(exportacao, [presente.normalizado, ausente.normalizado])

    resumo = gerar_resumo_markdown(relatorio)

    assert resumo.startswith("# ")
    cabecalho, tabela = resumo.split("| CNJ | Status | Ocorrências |", maxsplit=1)
    assert relatorio.gerado_em.isoformat() in cabecalho
    assert relatorio.escopo in cabecalho
    assert "| --- | --- | --- |" in tabela
    assert f"| {presente.normalizado} | cadastrado | 2, 4 |" in tabela
    assert f"| {ausente.normalizado} | nao_cadastrado_nesta_exportacao | — |" in tabela
    totais = next(linha for linha in resumo.splitlines() if linha.startswith("Totais:"))
    for esperado in (
        "esperados: 2", "cadastrados: 1", "não cadastrados nesta exportação: 1",
        "duplicadas: 1", "inválidas: 1",
    ):
        assert esperado in totais
    assert resumo.rstrip().endswith(ADVERTENCIA_CONFERENCIA)


def test_markdown_sem_esperados_preserva_advertencia_do_relatorio(tmp_path: Path) -> None:
    """Mesmo sem linhas, cabeçalho, totais e advertência não são omitidos."""
    exportacao = _ler_csv(tmp_path / "resumo_vazio.csv", [["Número"], [cnj_sintetico(seq=25)]])
    advertencia = ADVERTENCIA_CONFERENCIA + " Aviso adicional fictício."
    relatorio = replace(conferir(exportacao, []), advertencia=advertencia)

    resumo = gerar_resumo_markdown(relatorio)

    assert relatorio.escopo in resumo
    assert relatorio.gerado_em.isoformat() in resumo
    assert [linha for linha in resumo.splitlines() if linha.startswith("|")] == [
        "| CNJ | Status | Ocorrências |", "| --- | --- | --- |",
    ]
    for esperado in (
        "esperados: 0", "cadastrados: 0", "não cadastrados nesta exportação: 0",
        "duplicadas: 0", "inválidas: 0",
    ):
        assert esperado in resumo
    assert resumo.rstrip().endswith(advertencia)


@pytest.mark.parametrize("exportacao_vazia", [False, True], ids=["valida", "vazia"])
def test_conferir_com_banco_vazio_respeita_validade_da_exportacao(
    tmp_path: Path, exportacao_vazia: bool,
) -> None:
    """Banco sem esperados não libera a comparação contra uma exportação vazia."""
    linhas = [["Número"]]
    if not exportacao_vazia:
        linhas.append([cnj_sintetico(seq=26)])
    exportacao = _ler_csv(tmp_path / "banco_vazio.csv", linhas)

    with Banco(tmp_path / "vazio.sqlite3") as banco:
        if exportacao_vazia:
            with pytest.raises(ValueError, match="exportação sem entradas válidas"):
                conferir_com_banco(exportacao, banco)
        else:
            relatorio = conferir_com_banco(exportacao, banco)
            assert relatorio.entradas == ()
            assert relatorio.total_esperados == 0
            assert relatorio.cadastrados == relatorio.nao_cadastrados == 0


def test_conferir_com_banco_recusa_cnj_invalido_da_base(tmp_path: Path) -> None:
    """Dado malformado no banco é erro, não uma ausência na exportação."""
    numero = cnj_sintetico(seq=27)
    malformado = numero.replace("-", "/", 1)
    exportacao = _ler_csv(tmp_path / "banco_invalido.csv", [["Número"], [numero]])
    with Banco(tmp_path / "invalido.sqlite3") as banco:
        banco.processos.registrar_instancia(malformado, Instancia(fonte="fonte_ficticia"))

        with pytest.raises(ValueError) as capturada:
            conferir_com_banco(exportacao, banco)

    assert repr(malformado) in str(capturada.value)
    assert "formato deve ser" in str(capturada.value)
