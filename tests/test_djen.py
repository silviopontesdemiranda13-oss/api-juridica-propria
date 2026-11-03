"""Testes de publicações DJEN com transporte exclusivamente sintético."""
from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import date
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.fontes.base import FonteIndisponivel, RespostaTransporte
from api_juridica.fontes.djen import AdaptadorDjen, FiltrosDjen
from uteis import cnj_sintetico


INICIO = date(2026, 1, 1)
FIM = date(2026, 1, 31)


def resposta_json(dados: object) -> RespostaTransporte:
    """Produz JSON de teste sem acessar fontes externas."""
    return RespostaTransporte(200, json.dumps(dados).encode())


class TransporteFalso:
    """Registra URLs e devolve uma única resposta injetada."""

    def __init__(self, resposta: RespostaTransporte | Exception) -> None:
        self.resposta = resposta
        self.chamadas: list[dict[str, Any]] = []

    def requisitar(
        self, metodo: str, url: str, *, cabecalhos: dict[str, str] | None = None,
        corpo: bytes | None = None,
    ) -> RespostaTransporte:
        """Não oferece nenhuma implementação de rede."""
        self.chamadas.append({"metodo": metodo, "url": url, "cabecalhos": cabecalhos, "corpo": corpo})
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


def filtros_por_numero() -> FiltrosDjen:
    """Seleciona um CNJ sintético e uma janela fixa."""
    return FiltrosDjen(numero_processo=cnj_sintetico(), inicio=INICIO, fim=FIM)


def test_filtros_exigem_criterio_e_impedem_chamada_ampla() -> None:
    """Uma janela sozinha não autoriza varrer publicações."""
    transporte = TransporteFalso(resposta_json([]))
    with pytest.raises(ValueError, match="filtro|critério"):
        AdaptadorDjen(transporte).consultar_publicacoes(FiltrosDjen(inicio=INICIO, fim=FIM))
    assert transporte.chamadas == []


@pytest.mark.parametrize("vazio", ["", "   "])
def test_criterios_vazios_nao_contam_como_filtro(vazio: str) -> None:
    """Espaços em branco não tornam uma consulta específica."""
    with pytest.raises(ValueError):
        FiltrosDjen(nome_parte=vazio, inicio=INICIO, fim=FIM).validar()


def test_uf_sozinha_nao_e_criterio_suficiente() -> None:
    """A UF não substitui número de OAB, pessoa ou processo."""
    with pytest.raises(ValueError):
        FiltrosDjen(uf_oab="SP", inicio=INICIO, fim=FIM).validar()


def test_janela_invertida_e_rejeitada() -> None:
    """Datas invertidas não são silenciosamente trocadas."""
    with pytest.raises(ValueError, match="janela|início|inicio"):
        FiltrosDjen(nome_parte="Pessoa Fictícia", inicio=FIM, fim=INICIO).validar()


@pytest.mark.parametrize("uf", ["sp", "S", "SPX", "1P", "ÁB"])
def test_uf_exige_duas_letras_ascii_maiusculas(uf: str) -> None:
    """O adaptador não corrige a grafia da UF."""
    with pytest.raises(ValueError, match="UF|uf_oab"):
        FiltrosDjen(numero_oab="12345", uf_oab=uf, inicio=INICIO, fim=FIM).validar()


@pytest.mark.parametrize("criterio", ["numero_processo", "numero_oab", "nome_advogado", "nome_parte"])
def test_cada_criterio_e_suficiente_sem_uf_obrigatoria(criterio: str) -> None:
    """Não são impostas combinações de filtros fora do contrato."""
    FiltrosDjen(inicio=INICIO, fim=INICIO, **{criterio: "Critério Fictício"}).validar()


def test_filtros_sao_congelados() -> None:
    """A janela não muda após compor uma consulta."""
    filtros = filtros_por_numero()
    with pytest.raises(FrozenInstanceError):
        filtros.inicio = FIM  # type: ignore[misc]


@pytest.mark.parametrize("resposta, trecho", [
    (RespostaTransporte(503, b""), "503"),
    (RespostaTransporte(200, b"nao-json"), "JSON"),
    (RespostaTransporte(200, b"\xff"), "JSON"),
    (TimeoutError("tempo sintético esgotado"), "transporte"),
    (FonteIndisponivel("falha sintética"), "transporte"),
])
def test_transporte_ou_parse_com_erro_e_indisponivel(
    resposta: RespostaTransporte | Exception, trecho: str,
) -> None:
    """Falhas não podem ser apresentadas como ausência de publicação."""
    resultado = AdaptadorDjen(TransporteFalso(resposta)).consultar_publicacoes(filtros_por_numero())
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert resultado.erro and trecho in resultado.erro
    assert "encontrados" in resultado.resumo


@pytest.mark.parametrize("payload", [[], {"conteudo": []}, {"comunicacoes": []}, {"data": []}, {"itens": []}])
def test_resposta_vazia_valida_tem_nota_de_escopo(payload: object) -> None:
    """Vazio é restrito às publicações da janela, nunca aos autos."""
    resultado = AdaptadorDjen(TransporteFalso(resposta_json(payload))).consultar_publicacoes(filtros_por_numero())
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.erro is None
    assert resultado.resumo == {
        "encontrados": 0,
        "nota": "ausência de publicação na janela não significa ausência de movimentação",
    }
    assert resultado.observacoes == ()


@pytest.mark.parametrize("chave", [None, "conteudo", "comunicacoes", "data", "itens"])
def test_publicacao_completa_tem_proveniencia_e_janela(chave: str | None) -> None:
    """O conteúdo integral da publicação é preservado."""
    item = {
        "id": 123, "hash": "hash-ficticio", "siglaTribunal": "TFIC",
        "numeroProcesso": cnj_sintetico(), "texto": "Publicação de Pessoa Fictícia",
        "campo_desconhecido": {"preservar": [1, 2]},
    }
    payload: object = [item] if chave is None else {chave: [item]}
    resultado = AdaptadorDjen(TransporteFalso(resposta_json(payload))).consultar_publicacoes(filtros_por_numero())
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.resumo["encontrados"] == 1
    assert len(resultado.observacoes) == 1
    observacao = resultado.observacoes[0]
    assert observacao.tipo == "publicacao"
    assert observacao.cnj == validar(cnj_sintetico()).normalizado
    assert observacao.conteudo == item
    proveniencia = observacao.proveniencia
    assert proveniencia.fonte == "djen"
    assert proveniencia.versao_adaptador == "0.1.0"
    assert proveniencia.id_externo == "123"
    assert proveniencia.tribunal == "TFIC"
    assert proveniencia.janela_consulta == "2026-01-01..2026-01-31"
    assert proveniencia.coletado_em.tzinfo is not None
    assert proveniencia.filtros["numero_processo"] == cnj_sintetico()
    assert proveniencia.filtros["inicio"] == INICIO.isoformat()
    assert proveniencia.filtros["fim"] == FIM.isoformat()


def test_hash_substitui_id_ausente_sem_inventar_identificador() -> None:
    """O identificador alternativo é o hash efetivamente retornado."""
    resultado = AdaptadorDjen(TransporteFalso(resposta_json([
        {"hash": "hash-ficticio", "texto": "Texto fictício"},
    ]))).consultar_publicacoes(filtros_por_numero())
    assert resultado.observacoes[0].proveniencia.id_externo == "hash-ficticio"


def test_consulta_nominal_sem_cnj_na_publicacao_fica_explicita() -> None:
    """Sem identidade comprovada em consulta nominal, a observação não é armazenada.

    O item é contabilizado como ``sem_identidade`` no resumo — conteúdo sem
    processo atribuível nunca vira observação com cnj vazio.
    """
    filtros = FiltrosDjen(nome_parte="Pessoa Fictícia", inicio=INICIO, fim=FIM)
    item = {"texto": "Publicação fictícia sem número"}
    resultado = AdaptadorDjen(TransporteFalso(resposta_json([item]))).consultar_publicacoes(filtros)
    assert resultado.observacoes == ()
    assert resultado.resumo["sem_identidade"] == 1


@pytest.mark.parametrize("payload", [
    {}, None, "texto", {"conteudo": {}}, {"data": None},
    [1], {"conteudo": [None]}, [{"texto": "válido"}, "não-dict"],
])
def test_estrutura_desconhecida_e_indisponivel_nao_vazio(payload: object) -> None:
    """O contrato não homologado não é inferido a partir de outras estruturas."""
    resultado = AdaptadorDjen(TransporteFalso(resposta_json(payload))).consultar_publicacoes(filtros_por_numero())
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert resultado.erro and "estrutura de resposta não reconhecida (contrato DJEN não homologado)" in resultado.erro
    assert "encontrados" in resultado.resumo


def test_query_params_oficiais_codificados_sem_normalizar_literais() -> None:
    """Acentos, espaços e caracteres reservados são codificados pela URL."""
    filtros = FiltrosDjen(
        numero_processo=cnj_sintetico(), numero_oab="123/45 +",
        uf_oab="SP", nome_advogado="Advogada Fictícia & Associados",
        nome_parte="Pessoa Fictícia + Outra", inicio=INICIO, fim=FIM,
    )
    transporte = TransporteFalso(resposta_json([]))
    AdaptadorDjen(transporte, base_url="https://offline.invalid/").consultar_publicacoes(filtros)
    chamada = transporte.chamadas[0]
    assert chamada["metodo"] == "GET"
    assert chamada["corpo"] is None
    url = urlsplit(chamada["url"])
    assert url.scheme == "https" and url.netloc == "offline.invalid"
    assert url.path == "/api/v1/comunicacao"
    assert parse_qs(url.query) == {
        "numeroProcesso": [cnj_sintetico()], "numeroOab": ["123/45 +"], "ufOab": ["SP"],
        "nomeAdvogado": ["Advogada Fictícia & Associados"], "nomeParte": ["Pessoa Fictícia + Outra"],
        "dataDisponibilizacaoInicio": ["2026-01-01"], "dataDisponibilizacaoFim": ["2026-01-31"],
    }


def test_query_omite_opcionais_ausentes() -> None:
    """None não vira a string literal 'None' na consulta."""
    transporte = TransporteFalso(resposta_json([]))
    AdaptadorDjen(transporte).consultar_publicacoes(filtros_por_numero())
    params = parse_qs(urlsplit(transporte.chamadas[0]["url"]).query)
    assert set(params) == {"numeroProcesso", "dataDisponibilizacaoInicio", "dataDisponibilizacaoFim"}


def test_transporte_e_obrigatoriamente_injetado() -> None:
    """Não há cliente HTTP criado por conveniência."""
    with pytest.raises(TypeError):
        AdaptadorDjen()  # type: ignore[call-arg]
