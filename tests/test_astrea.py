"""Testes sintéticos do leitor estrito de exportações Astrea."""
from __future__ import annotations

import builtins
import csv
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from api_juridica.cnj import validar
from api_juridica.fontes.astrea import ler_exportacao, ler_exportacao_csv, ler_exportacao_xlsx
from uteis import cnj_com_dv_errado, cnj_sintetico


def gravar_csv(caminho: Path, linhas: list[list[object]]) -> Path:
    """Grava células fictícias sem perder a numeração das linhas."""
    with caminho.open("w", encoding="utf-8", newline="") as arquivo:
        csv.writer(arquivo).writerows(linhas)
    return caminho


def gravar_xlsx(caminho: Path) -> Path:
    """Cria abas distintas para testar seleção, duplicatas e célula numérica."""
    from openpyxl import Workbook

    livro = Workbook()
    ativa = livro.active
    assert ativa is not None
    ativa.title = "Aba ativa fictícia"
    ativa.append(["Número"])
    ativa.append([cnj_sintetico(seq=7)])
    processos = livro.create_sheet("Processos fictícios")
    processos.append(["Tipo", " Número ", "Título"])
    processos.append(["Processo", cnj_sintetico(), "Caso fictício"])
    processos.append([" Processo ", cnj_sintetico(), "Duplicata fictícia"])
    processos.append(["Caso", cnj_sintetico(seq=2), "Não é processo"])
    processos.append(["Processo", 12345, "Número Excel não é CNJ textual"])
    processos.append(["Processo", cnj_com_dv_errado(), "DV inválido"])
    processos.append(["Processo", None, "Célula vazia"])
    processos.append(["Processo", validar(cnj_sintetico(seq=3)).normalizado, "Texto de 20 dígitos"])
    livro.save(caminho)
    livro.close()
    return caminho


def test_csv_preserva_duplicatas_e_linhas(tmp_path: Path) -> None:
    """Cada ocorrência permanece uma entrada independente."""
    numero = cnj_sintetico()
    caminho = gravar_csv(tmp_path / "exportacao.csv", [["Número"], [numero], [numero]])
    exportacao = ler_exportacao_csv(caminho)
    assert exportacao.caminho == str(caminho)
    assert exportacao.aba is None
    assert len(exportacao.entradas) == 2
    assert [entrada.linha for entrada in exportacao.entradas] == [2, 3]
    assert [entrada.literal for entrada in exportacao.entradas] == [numero, numero]
    assert all(entrada.aba is None for entrada in exportacao.entradas)
    assert exportacao.invalidas == ()
    assert not exportacao.vazia()


def test_csv_tipo_processo_e_filtro_estrito(tmp_path: Path) -> None:
    """Caso, menção e diferenças de caixa não são processos."""
    numero = cnj_sintetico()
    caminho = gravar_csv(tmp_path / "exportacao.csv", [
        ["Tipo", "Número", "Título"], ["Caso", numero, "Menção"],
        [" Processo ", numero, "Processo fictício"], ["processo", numero, "Caixa diferente"],
        ["", numero, "Tipo ausente"],
    ])
    exportacao = ler_exportacao_csv(caminho)
    assert len(exportacao.entradas) == 1
    assert exportacao.entradas[0].linha == 3
    assert exportacao.invalidas == ()


def test_csv_numero_nao_vem_do_titulo(tmp_path: Path) -> None:
    """Um título parecido com CNJ não substitui o campo Número."""
    caminho = gravar_csv(tmp_path / "exportacao.csv", [
        ["Número", "Título"], ["Título fictício inválido", cnj_sintetico()],
    ])
    exportacao = ler_exportacao_csv(caminho)
    assert exportacao.vazia()
    assert len(exportacao.invalidas) == 1
    assert exportacao.invalidas[0].literal == "Título fictício inválido"
    assert exportacao.invalidas[0].linha == 2
    assert "formato" in exportacao.invalidas[0].motivo


@pytest.mark.parametrize("cabecalho", ["numero", "número", "Número processo", "Título", "Numero"])
def test_csv_cabecalho_deve_ser_exatamente_numero(tmp_path: Path, cabecalho: str) -> None:
    """Não se infere uma coluna por semelhança do cabeçalho."""
    caminho = gravar_csv(tmp_path / "exportacao.csv", [[cabecalho], [cnj_sintetico()]])
    with pytest.raises(ValueError, match="exportação sem coluna Número"):
        ler_exportacao_csv(caminho)


def test_csv_strip_apenas_nas_bordas_do_cabecalho_e_literal_preservado(tmp_path: Path) -> None:
    """A tolerância documentada não altera o literal registrado."""
    literal = f"  {cnj_sintetico()}  "
    caminho = gravar_csv(tmp_path / "exportacao.csv", [[" Número "], [literal]])
    entrada = ler_exportacao_csv(caminho).entradas[0]
    assert entrada.literal == literal
    assert entrada.cnj == validar(cnj_sintetico())


def test_csv_formatado_e_vinte_digitos_sao_aceitos(tmp_path: Path) -> None:
    """Os dois formatos oficiais representam entradas distintas."""
    formatado = cnj_sintetico()
    normalizado = validar(formatado).normalizado
    caminho = gravar_csv(tmp_path / "exportacao.csv", [["Número"], [formatado], [normalizado]])
    exportacao = ler_exportacao(caminho)
    assert [entrada.literal for entrada in exportacao.entradas] == [formatado, normalizado]
    assert exportacao.entradas[0].cnj == exportacao.entradas[1].cnj


def test_csv_celulas_vazias_ou_linhas_curtas_sao_ignoradas(tmp_path: Path) -> None:
    """Ausência de célula não produz erro nem processo fictício."""
    caminho = gravar_csv(tmp_path / "exportacao.csv", [
        ["Título", "Número"], ["sem número"], ["vazio", ""], ["espaços", "  "], [],
    ])
    exportacao = ler_exportacao_csv(caminho)
    assert exportacao.vazia()
    assert exportacao.invalidas == ()


def test_csv_somente_cabecalho_e_exportacao_vazia(tmp_path: Path) -> None:
    """Uma exportação sem dados não é uma lista de ausências."""
    exportacao = ler_exportacao_csv(gravar_csv(tmp_path / "vazia.csv", [["Número"]]))
    assert exportacao.vazia()
    assert exportacao.entradas == ()
    assert exportacao.invalidas == ()


def test_csv_arquivo_sem_cabecalho_falha(tmp_path: Path) -> None:
    """Um arquivo vazio não é uma exportação válida sem processos."""
    with pytest.raises(ValueError, match="exportação sem coluna Número"):
        ler_exportacao_csv(gravar_csv(tmp_path / "sem_cabecalho.csv", []))


def test_csv_apenas_invalidas_continua_vazia_com_diagnosticos(tmp_path: Path) -> None:
    """Formato e DV inválidos são expostos sem reparo."""
    numero = cnj_sintetico()
    malformado = numero.replace("-", "/", 1)
    caminho = gravar_csv(tmp_path / "invalidas.csv", [["Número"], [malformado], [cnj_com_dv_errado()]])
    exportacao = ler_exportacao_csv(caminho)
    assert exportacao.vazia()
    assert len(exportacao.invalidas) == 2
    assert exportacao.invalidas[0].literal == malformado
    assert "formato" in exportacao.invalidas[0].motivo
    assert "verificador" in exportacao.invalidas[1].motivo


def test_csv_bom_utf8_nao_altera_cabecalho(tmp_path: Path) -> None:
    """O BOM é marca de codificação, não parte do nome da coluna."""
    caminho = tmp_path / "bom.csv"
    caminho.write_text(f"Número\n{cnj_sintetico()}\n", encoding="utf-8-sig")
    assert len(ler_exportacao_csv(caminho).entradas) == 1


def test_xlsx_aba_nomeada_aplica_as_mesmas_regras(tmp_path: Path) -> None:
    """Duplicatas, tipo, DV e números Excel têm tratamento explícito."""
    caminho = gravar_xlsx(tmp_path / "exportacao.xlsx")
    exportacao = ler_exportacao_xlsx(caminho, aba="Processos fictícios")
    assert exportacao.caminho == str(caminho)
    assert exportacao.aba == "Processos fictícios"
    assert [entrada.linha for entrada in exportacao.entradas] == [2, 3, 8]
    assert len(exportacao.entradas) == 3
    assert exportacao.entradas[0].cnj == exportacao.entradas[1].cnj
    assert all(entrada.aba == "Processos fictícios" for entrada in exportacao.entradas)
    assert [entrada.linha for entrada in exportacao.invalidas] == [5, 6]
    assert exportacao.invalidas[0].literal == "12345"
    assert exportacao.invalidas[0].motivo == "célula não-texto; número de processo deve estar como texto"
    assert "verificador" in exportacao.invalidas[1].motivo


def test_xlsx_sem_nome_seleciona_aba_ativa(tmp_path: Path) -> None:
    """Não se escolhe uma aba por seu título parecer uma exportação."""
    exportacao = ler_exportacao_xlsx(gravar_xlsx(tmp_path / "exportacao.xlsx"))
    assert exportacao.aba == "Aba ativa fictícia"
    assert len(exportacao.entradas) == 1
    assert exportacao.entradas[0].cnj == validar(cnj_sintetico(seq=7))
    assert exportacao.invalidas == ()


def test_xlsx_sem_coluna_numero_falha(tmp_path: Path) -> None:
    """A regra de cabeçalho também é estrita em planilhas."""
    from openpyxl import Workbook

    caminho = tmp_path / "sem_numero.xlsx"
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.append(["Título"])
    aba.append([cnj_sintetico()])
    livro.save(caminho)
    livro.close()
    with pytest.raises(ValueError, match="exportação sem coluna Número"):
        ler_exportacao_xlsx(caminho)


def test_xlsx_apenas_invalida_e_vazia(tmp_path: Path) -> None:
    """Uma célula numérica não pode tornar a base válida por conversão."""
    from openpyxl import Workbook

    caminho = tmp_path / "invalida.xlsx"
    livro = Workbook()
    aba = livro.active
    assert aba is not None
    aba.append(["Número"])
    aba.append([12345])
    livro.save(caminho)
    livro.close()
    exportacao = ler_exportacao_xlsx(caminho)
    assert exportacao.vazia()
    assert len(exportacao.invalidas) == 1


@pytest.mark.parametrize("sufixo", [".xlsx", ".XLSX", ".xlsm"])
def test_despacho_xlsx_e_xlsm_sem_diferenca_de_caixa(tmp_path: Path, sufixo: str) -> None:
    """Os formatos OOXML são reconhecidos somente pelo sufixo suportado."""
    caminho = gravar_xlsx(tmp_path / f"exportacao{sufixo}")
    assert ler_exportacao(caminho, aba="Processos fictícios").aba == "Processos fictícios"


def test_despacho_csv_maiusculo(tmp_path: Path) -> None:
    """A extensão CSV é independente de caixa."""
    caminho = gravar_csv(tmp_path / "exportacao.CSV", [["Número"], [cnj_sintetico()]])
    assert len(ler_exportacao(caminho).entradas) == 1


def test_sufixo_desconhecido_falha(tmp_path: Path) -> None:
    """Arquivos não suportados não são interpretados por adivinhação."""
    with pytest.raises(ValueError):
        ler_exportacao(tmp_path / "exportacao.xls")


def test_arquivo_inexistente_nao_vira_exportacao_vazia(tmp_path: Path) -> None:
    """Erro de leitura permanece erro, nunca uma base vazia."""
    with pytest.raises(FileNotFoundError):
        ler_exportacao_csv(tmp_path / "inexistente.csv")


def test_openpyxl_ausente_tem_instrucao_clara(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dependência opcional só é necessária no caminho XLSX."""
    caminho = gravar_xlsx(tmp_path / "exportacao.xlsx")
    original = builtins.__import__

    def importar(nome: str, *args: Any, **kwargs: Any) -> Any:
        """Simula ausência da dependência sem alterar o ambiente."""
        if nome == "openpyxl":
            raise ImportError("dependência ausente sinteticamente")
        return original(nome, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", importar)
    with pytest.raises(ImportError, match="instale openpyxl"):
        ler_exportacao_xlsx(caminho)
    csv_path = gravar_csv(tmp_path / "independente.csv", [["Número"], [cnj_sintetico()]])
    assert not ler_exportacao_csv(csv_path).vazia()


def test_modelos_de_exportacao_sao_congelados(tmp_path: Path) -> None:
    """As linhas e literais não mudam depois da leitura."""
    caminho = gravar_csv(tmp_path / "exportacao.csv", [["Número"], [cnj_sintetico()], ["inválido"]])
    exportacao = ler_exportacao_csv(caminho)
    with pytest.raises(FrozenInstanceError):
        exportacao.aba = "Outra"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        exportacao.entradas[0].linha = 99  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        exportacao.invalidas[0].motivo = "outro"  # type: ignore[misc]
