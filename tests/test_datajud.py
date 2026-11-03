"""Testes sintéticos da cobertura e paginação DataJud, sem rede."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.fontes.base import RespostaTransporte
from api_juridica.fontes.catalogo import CatalogoTribunais
from api_juridica.fontes.datajud import AdaptadorDataJud
from uteis import cnj_com_dv_errado, cnj_sintetico


def resposta_json(dados: object, status: int = 200) -> RespostaTransporte:
    """Serializa exclusivamente payloads sintéticos."""
    return RespostaTransporte(status, json.dumps(dados).encode("utf-8"))


def hit_sintetico(indice: int = 0, numero: object = None) -> dict[str, Any]:
    """Cria registros distintos do mesmo CNJ em graus fictícios."""
    return {
        "_id": f"registro-ficticio-{indice}",
        "_source": {
            "numeroProcesso": cnj_sintetico() if numero is None else numero,
            "grau": f"G{indice + 1}",
            "classe": {"codigo": 123, "nome": "Classe Fictícia"},
            "assuntos": [{"codigo": 456, "nome": "Assunto Fictício"}],
            "orgaoJulgador": {"nome": "Órgão Fictício"},
            "sistema": {"nome": "Sistema Fictício"},
            "nivelSigilo": 0,
            "movimentos": [{"nome": "Movimento Fictício", "dataHora": "2026-01-02T03:04:05Z"}],
            "@timestamp": "2026-01-03T03:04:05Z",
            "dataHoraUltimaAtualizacao": "2026-01-02T03:04:05Z",
            "campo_nao_relevante": "fora da capa",
        },
    }


def pagina(total: int, hits: list[dict[str, Any]], relacao: str = "eq") -> RespostaTransporte:
    """Produz uma página sintética com total explícito."""
    return resposta_json({"hits": {"total": {"value": total, "relation": relacao}, "hits": hits}})


class TransporteFalso:
    """Transporte injetado que responde apenas a deslocamentos planejados."""

    def __init__(self, respostas: dict[int, RespostaTransporte | Exception]) -> None:
        self.respostas = respostas
        self.chamadas: list[dict[str, Any]] = []

    def requisitar(
        self, metodo: str, url: str, *, cabecalhos: dict[str, str] | None = None,
        corpo: bytes | None = None,
    ) -> RespostaTransporte:
        """Registra a consulta sem abrir conexões."""
        payload = json.loads(corpo or b"{}")
        self.chamadas.append({"metodo": metodo, "url": url, "cabecalhos": cabecalhos, "payload": payload})
        resposta = self.respostas[payload["from"]]
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def test_alias_ausente_nao_chama_transporte() -> None:
    """O catálogo vazio bloqueia a consulta sem adivinhar tribunal."""
    transporte = TransporteFalso({})
    cnj = validar(cnj_sintetico())
    resultado = AdaptadorDataJud(transporte).consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.NAO_VERIFICADO
    assert resultado.erro == "alias do tribunal não homologado no catálogo"
    assert resultado.resumo == {"segmento": cnj.segmento, "tribunal": cnj.tribunal}
    assert transporte.chamadas == []


def test_alias_explicito_prevalece_sobre_catalogo(tmp_path: Path) -> None:
    """A injeção explícita não é substituída pelo catálogo."""
    caminho = tmp_path / "catalogo.json"
    caminho.write_text(json.dumps({"versao": 1, "entradas": {
        "8.26": {"alias": "ficticio_catalogado", "nome": "Fictício", "verificado": True},
    }}), encoding="utf-8")
    transporte = TransporteFalso({0: pagina(0, [])})
    adaptador = AdaptadorDataJud(transporte, alias="ficticio_explicito", catalogo=CatalogoTribunais(caminho))
    resultado = adaptador.consultar_cnj(validar(cnj_sintetico()))
    assert resultado.resumo["alias"] == "ficticio_explicito"
    assert "/ficticio_explicito/_search" in transporte.chamadas[0]["url"]


def test_alias_verificado_do_catalogo_e_utilizado(tmp_path: Path) -> None:
    """Sem alias explícito, somente o catálogo homologado autoriza a rota."""
    caminho = tmp_path / "catalogo.json"
    caminho.write_text(json.dumps({"versao": 1, "entradas": {
        "8.26": {"alias": "ficticio_catalogado", "nome": "Fictício", "verificado": True},
    }}), encoding="utf-8")
    transporte = TransporteFalso({0: pagina(0, [])})
    resultado = AdaptadorDataJud(transporte, catalogo=CatalogoTribunais(caminho)).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.resumo["alias"] == "ficticio_catalogado"


def test_tres_hits_mesmo_cnj_preservam_instancias_e_proveniencia() -> None:
    """Cada hit gera sua própria capa, mesmo repetindo o CNJ."""
    cnj = validar(cnj_sintetico())
    hits = [hit_sintetico(i) for i in range(3)]
    hits[1]["_source"]["numeroProcesso"] = cnj.normalizado
    transporte = TransporteFalso({0: pagina(3, hits)})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", base_url="https://offline.invalid/base/").consultar_cnj(cnj)
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.erro is None
    assert resultado.resumo == {
        "alias": "ficticio", "total_reportado": 3, "coletados": 3,
        "paginas": 1, "divergentes": 0, "invalidos": 0, "relacao_total": "eq",
    }
    assert len(resultado.observacoes) == 3
    for indice, observacao in enumerate(resultado.observacoes):
        assert observacao.cnj == cnj.normalizado
        assert observacao.tipo == "capa"
        assert observacao.conteudo == {k: v for k, v in hits[indice]["_source"].items() if k != "campo_nao_relevante"}
        proveniencia = observacao.proveniencia
        assert proveniencia.fonte == "datajud"
        assert proveniencia.versao_adaptador == "0.1.0"
        assert proveniencia.id_externo == f"registro-ficticio-{indice}"
        assert proveniencia.tribunal == "ficticio"
        assert proveniencia.grau == f"G{indice + 1}"
        assert proveniencia.cursor_paginacao == "0"
        assert proveniencia.coletado_em.tzinfo is not None
        assert proveniencia.atualizacao_origem_em == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        assert proveniencia.filtros == {"numeroProcesso": cnj.formatado, "size": 100}
    chamada = transporte.chamadas[0]
    assert chamada["metodo"] == "POST"
    assert chamada["url"] == "https://offline.invalid/base/ficticio/_search"
    assert chamada["payload"] == {
        "query": {"term": {"numeroProcesso": cnj.formatado}},
        "size": 100, "from": 0, "sort": [{"@timestamp": "asc"}],
    }
    assert chamada["cabecalhos"]["Content-Type"] == "application/json"
    assert "Authorization" not in chamada["cabecalhos"]


def test_paginacao_percorre_paginas_e_registra_cursor() -> None:
    """O tamanho da primeira página não pode esconder registros seguintes."""
    transporte = TransporteFalso({
        0: pagina(5, [hit_sintetico(0), hit_sintetico(1)]),
        2: pagina(5, [hit_sintetico(2), hit_sintetico(3)]),
        4: pagina(5, [hit_sintetico(4)]),
    })
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_pagina=2).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.resumo["coletados"] == 5
    assert resultado.resumo["paginas"] == 3
    assert [c["payload"]["from"] for c in transporte.chamadas] == [0, 2, 4]
    assert [o.proveniencia.cursor_paginacao for o in resultado.observacoes] == ["0", "0", "2", "2", "4"]


def test_limite_de_registros_nao_declara_completo_250_resultados() -> None:
    """O total reportado governa a cobertura, não o sucesso da primeira página."""
    transporte = TransporteFalso({0: pagina(250, [hit_sintetico(i) for i in range(100)])})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_registros=100).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert resultado.resumo["total_reportado"] == 250
    assert resultado.resumo["coletados"] == 100
    assert resultado.resumo["aviso"]
    assert len(resultado.observacoes) == 100
    assert len(transporte.chamadas) == 1


def test_limite_menor_que_pagina_nao_coleta_acima_do_orcamento() -> None:
    """A página pode ser maior que o orçamento sem inflar a coleta."""
    transporte = TransporteFalso({0: pagina(4, [hit_sintetico(i) for i in range(4)])})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_pagina=4, limite_registros=2).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert resultado.resumo["coletados"] == 2
    assert len(resultado.observacoes) == 2
    assert transporte.chamadas[0]["payload"]["size"] == 4


def test_pagina_curta_antes_do_total_resulta_parcial() -> None:
    """Página curta não autoriza afirmar cobertura de um total maior."""
    transporte = TransporteFalso({0: pagina(5, [hit_sintetico()])})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_pagina=2).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert resultado.resumo["aviso"]
    assert len(transporte.chamadas) == 1


def test_janela_elasticsearch_interrompe_em_dez_mil() -> None:
    """Nenhuma requisição usa deslocamento igual ou superior a dez mil."""
    hit_invalido = hit_sintetico(numero="CNJ sintético malformado")
    transporte = TransporteFalso({0: pagina(10001, [hit_invalido] * 10000)})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_pagina=10000, limite_registros=20000).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.PARCIAL
    assert resultado.resumo["coletados"] == 10000
    assert resultado.resumo["invalidos"] == 10000
    assert "elasticsearch" in resultado.resumo["aviso"].lower()
    assert len(transporte.chamadas) == 1


def test_zero_resultados_e_sucesso_com_escopo_explicito() -> None:
    """Zero confirmado pelo payload é diferente de falha de consulta."""
    transporte = TransporteFalso({0: pagina(0, [])})
    resultado = AdaptadorDataJud(transporte, alias="ficticio").consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.resumo["total_reportado"] == resultado.resumo["coletados"] == 0
    assert resultado.resumo["paginas"] == 1
    assert resultado.resumo["nota"]
    assert resultado.erro is None


@pytest.mark.parametrize("resposta, trecho", [
    (RespostaTransporte(500, "falha sintética".encode()), "500"),
    (RespostaTransporte(200, b"nao-json"), "JSON"),
    (RespostaTransporte(200, b"\xff"), "JSON"),
    (resposta_json({}), "resposta inesperada"),
    (resposta_json({"hits": []}), "resposta inesperada"),
    (resposta_json({"hits": {"total": {"value": 1}}}), "resposta inesperada"),
    (resposta_json({"hits": {"total": {"value": "1"}, "hits": []}}), "resposta inesperada"),
    (resposta_json({"hits": {"total": {"value": True}, "hits": []}}), "resposta inesperada"),
    (resposta_json({"hits": {"total": {"value": -1}, "hits": []}}), "resposta inesperada"),
    (resposta_json({"hits": {"total": {"value": 1}, "hits": [None]}}), "resposta inesperada"),
    (TimeoutError("tempo sintético esgotado"), "transporte"),
])
def test_falhas_nunca_se_passam_por_vazio(resposta: RespostaTransporte | Exception, trecho: str) -> None:
    """Status, transporte e parse malsucedidos mantêm erro descritivo."""
    transporte = TransporteFalso({0: resposta})
    resultado = AdaptadorDataJud(transporte, alias="ficticio").consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert resultado.erro and trecho in resultado.erro
    assert {"alias", "total_reportado", "coletados", "paginas", "divergentes", "invalidos"} <= resultado.resumo.keys()


def test_invalidos_e_divergentes_sao_contados_sem_observacoes_indevidas() -> None:
    """Nem CNJs incorretos nem outro processo contaminam o resultado."""
    transporte = TransporteFalso({0: pagina(4, [
        hit_sintetico(), hit_sintetico(1, cnj_sintetico(seq=2)),
        hit_sintetico(2, cnj_com_dv_errado()), hit_sintetico(3, "título fictício"),
    ])})
    resultado = AdaptadorDataJud(transporte, alias="ficticio").consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert resultado.resumo["coletados"] == 4
    assert resultado.resumo["divergentes"] == 1
    assert resultado.resumo["invalidos"] == 2
    assert len(resultado.observacoes) == 1


def test_timestamp_nao_parseavel_nao_e_inventado() -> None:
    """A capa continua utilizável sem presumir data de atualização."""
    hit = hit_sintetico()
    hit["_source"]["dataHoraUltimaAtualizacao"] = "não é data"
    resultado = AdaptadorDataJud(TransporteFalso({0: pagina(1, [hit])}), alias="ficticio").consultar_cnj(validar(cnj_sintetico()))
    assert resultado.observacoes[0].proveniencia.atualizacao_origem_em is None
    assert resultado.observacoes[0].conteudo["dataHoraUltimaAtualizacao"] == "não é data"


def test_falha_em_pagina_seguinte_preserva_coleta_sem_declarar_completo() -> None:
    """Uma falha tardia não apaga a proveniência já obtida."""
    transporte = TransporteFalso({0: pagina(2, [hit_sintetico()]), 1: RespostaTransporte(503, b"")})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", limite_pagina=1).consultar_cnj(validar(cnj_sintetico()))
    assert resultado.estado is EstadoCobertura.INDISPONIVEL
    assert resultado.erro and "503" in resultado.erro
    assert resultado.resumo["coletados"] == 1
    assert len(resultado.observacoes) == 1


@pytest.mark.parametrize("modo", ["sucesso", "http", "json", "excecao"])
def test_api_key_apenas_no_cabecalho_nunca_em_erro_resumo_ou_log(
    modo: str, caplog: pytest.LogCaptureFixture,
) -> None:
    """Nem exceções hostis podem vazar a credencial injetada."""
    segredo = "CHAVE_SINTETICA_NAO_REAL_42"
    respostas: dict[str, RespostaTransporte | Exception] = {
        "sucesso": pagina(0, []), "http": RespostaTransporte(500, segredo.encode()),
        "json": RespostaTransporte(200, segredo.encode()), "excecao": RuntimeError(f"falha com {segredo}"),
    }
    transporte = TransporteFalso({0: respostas[modo]})
    resultado = AdaptadorDataJud(transporte, alias="ficticio", api_key=segredo).consultar_cnj(validar(cnj_sintetico()))
    assert transporte.chamadas[0]["cabecalhos"]["Authorization"] == f"APIKey.key {segredo}"
    assert segredo not in json.dumps(resultado.resumo)
    assert segredo not in (resultado.erro or "")
    assert segredo not in caplog.text


@pytest.mark.parametrize("opcoes", [
    {"limite_pagina": 0}, {"limite_pagina": -1},
    {"limite_registros": 0}, {"limite_registros": -1},
])
def test_limites_invalidos_falham_antes_da_consulta(opcoes: dict[str, int]) -> None:
    """Limites inválidos não geram loops ou sucessos vazios."""
    with pytest.raises(ValueError):
        AdaptadorDataJud(TransporteFalso({}), alias="ficticio", **opcoes)


def test_transporte_e_obrigatoriamente_injetado() -> None:
    """O adaptador não possui cliente de rede padrão."""
    with pytest.raises(TypeError):
        AdaptadorDataJud()  # type: ignore[call-arg]
