"""Testes offline do catálogo homologável e dos contratos de transporte."""
from __future__ import annotations

import json
import logging
from abc import ABC
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.fontes.base import (
    AdaptadorFonte,
    FonteIndisponivel,
    RespostaTransporte,
    resultado_indisponivel,
)
from api_juridica.fontes.catalogo import CatalogoTribunais
from uteis import cnj_sintetico


def test_catalogo_distribuido_deliberadamente_vazio() -> None:
    """O pacote não homologa aliases por suposição."""
    catalogo = CatalogoTribunais()
    assert catalogo.resolver(validar(cnj_sintetico())) is None
    import api_juridica.fontes.catalogo as modulo

    assert modulo.__file__ is not None
    caminho = Path(modulo.__file__).with_name("catalogo_datajud.json")
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    assert dados["versao"] == 0
    assert dados["entradas"] == {}
    assert "https://datajud-wiki.cnj.jus.br/api-publica/endpoints" in dados["_aviso"]


def test_catalogo_so_resolve_entradas_explicitamente_verificadas(tmp_path: Path) -> None:
    """Uma entrada não verificada ou ausente nunca vira alias."""
    caminho = tmp_path / "catalogo.json"
    caminho.write_text(json.dumps({
        "versao": 1,
        "entradas": {
            "8.26": {"alias": "tribunal_ficticio_a", "nome": "Tribunal Fictício A", "verificado": True},
            "8.27": {"alias": "tribunal_ficticio_b", "nome": "Tribunal Fictício B", "verificado": False},
        },
    }), encoding="utf-8")
    catalogo = CatalogoTribunais(str(caminho))
    assert catalogo.resolver(validar(cnj_sintetico(tribunal=26))) == "tribunal_ficticio_a"
    assert catalogo.resolver(validar(cnj_sintetico(tribunal=27))) is None
    assert catalogo.resolver(validar(cnj_sintetico(tribunal=28))) is None


def test_catalogo_inexistente_avisa_sem_criar_arquivo(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """Ausência do arquivo não pode causar homologação implícita."""
    caminho = tmp_path / "inexistente.json"
    with caplog.at_level(logging.WARNING):
        catalogo = CatalogoTribunais(caminho)
    assert catalogo.resolver(validar(cnj_sintetico())) is None
    assert not caminho.exists()
    assert any(registro.levelno >= logging.WARNING for registro in caplog.records)


def test_catalogo_json_invalido_falha_explicitamente(tmp_path: Path) -> None:
    """Falha de parse não é confundida com catálogo vazio."""
    caminho = tmp_path / "catalogo.json"
    caminho.write_text("{json inválido", encoding="utf-8")
    with pytest.raises(ValueError):
        CatalogoTribunais(caminho)


@pytest.mark.parametrize("dados", [
    [],
    {"versao": "1", "entradas": {}},
    {"versao": 1, "entradas": []},
    {"versao": 1, "entradas": {"8.26": {"alias": "ficticio", "nome": "Fictício", "verificado": "true"}}},
])
def test_catalogo_rejeita_estrutura_ambigua(tmp_path: Path, dados: object) -> None:
    """Somente booleano verdadeiro homologa uma entrada bem formada."""
    caminho = tmp_path / "catalogo.json"
    caminho.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(ValueError):
        CatalogoTribunais(caminho)


def test_resposta_transporte_congelada_e_cabecalhos_independentes() -> None:
    """Respostas não compartilham o dicionário padrão."""
    primeira = RespostaTransporte(200, b"{}")
    segunda = RespostaTransporte(200, b"[]")
    primeira.cabecalhos["X-Ficticio"] = "valor"
    assert segunda.cabecalhos == {}
    with pytest.raises(FrozenInstanceError):
        primeira.status = 500  # type: ignore[misc]


def test_helper_indisponivel_explica_erro_e_versao() -> None:
    """Indisponibilidade é um resultado explícito, não um sucesso vazio."""
    resultado = resultado_indisponivel("ficticia", "0.1.0", "HTTP 503 sintético")
    assert resultado.fonte == "ficticia"
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert resultado.erro and "503" in resultado.erro
    assert resultado.resumo["versao_adaptador"] == "0.1.0"
    assert resultado.observacoes == ()
    erro = FonteIndisponivel("falha sintética")
    assert erro.motivo == "falha sintética"
    assert "falha sintética" in str(erro)


def test_base_permite_metodos_de_consulta_especificos() -> None:
    """A base não impõe uma assinatura de consulta aos adaptadores."""
    class FonteFicticia(AdaptadorFonte):
        """Adaptador sintético sem método universal de consulta."""

        nome = "ficticia"
        versao = "0.1.0"

    assert isinstance(FonteFicticia(), ABC)
    assert FonteFicticia.nome == "ficticia"
