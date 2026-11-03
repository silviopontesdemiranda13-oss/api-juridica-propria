"""Integração full-stack: API + banco + fila + worker + conferência montados."""
from __future__ import annotations

from pathlib import Path

import pytest

from api_juridica.composicao import montar
from api_juridica.cnj import validar
from api_juridica.estados import EstadoCobertura
from api_juridica.modelos import Observacao, Proveniencia, ResultadoFonte, agora_utc
from api_juridica.worker import rodar_ciclo
from cliente_teste import ClienteTeste
from uteis import cnj_sintetico

CHAVE = "ak_integracao_teste_0123456789abcdef"


class AdaptadorFake:
    """Adaptador sintético com consultar_cnj, para o fluxo completo offline."""

    nome = "fonte_fake"
    versao = "0.1.0"

    def __init__(self, estado: EstadoCobertura, observacoes: tuple[Observacao, ...] = ()) -> None:
        self._estado = estado
        self._observacoes = observacoes

    def consultar_cnj(self, cnj) -> ResultadoFonte:
        return ResultadoFonte(
            fonte=self.nome, estado=self._estado, observacoes=self._observacoes
        )


def _observacao(cnj_normalizado: str) -> Observacao:
    return Observacao.criar(
        cnj=cnj_normalizado,
        tipo="capa",
        conteudo={"classe": "0001", "grau": "G1"},
        proveniencia=Proveniencia(
            fonte="fonte_fake", coletado_em=agora_utc(), versao_adaptador="0.1.0"
        ),
    )


@pytest.fixture
def montagem(tmp_path: Path):
    composicao = montar(tmp_path / "integracao.sqlite3")
    composicao.banco.chaves.criar(CHAVE, "teste-integracao")
    try:
        yield composicao
    finally:
        composicao.fechar()


def test_saude_e_autenticacao_na_montagem_real(montagem) -> None:
    cliente = ClienteTeste(montagem.app)
    assert cliente.requisicao("GET", "/saude", chave=None).status == 200
    errada = cliente.requisicao("GET", "/v1/consultas/abc", chave="ak_errada_0123456789abcdef")
    assert errada.status == 401
    assert errada.json()["erro"]["codigo"] == "nao_autenticado"


def test_fluxo_completo_consulta_atualizacao_e_conferencia(montagem, tmp_path: Path) -> None:
    caminho_banco = tmp_path / "integracao.sqlite3"
    cnj = cnj_sintetico(seq=42)
    cnj_normalizado = validar(cnj).normalizado
    cliente = ClienteTeste(montagem.app)

    # 1) consulta submetida pela API fica pendente
    resposta = cliente.requisicao("POST", "/v1/consultas", corpo_json={"cnj": cnj}, chave=CHAVE)
    assert resposta.status == 202
    id_consulta = resposta.json()["id"]
    assert resposta.json()["estado"] == "pendente"

    # 2) sem fontes homologadas, o worker conclui com cobertura honesta
    assert rodar_ciclo(montagem.fila, montagem.banco, montagem.executor) == 1
    corpo = cliente.requisicao("GET", f"/v1/consultas/{id_consulta}", chave=CHAVE).json()
    assert corpo["estado"] == "concluida"
    assert corpo["cobertura_resumida"] == "nao_verificado"

    # 3) processo sem coleta: 404 com semântica de não-inexistência
    resp404 = cliente.requisicao("GET", f"/v1/processos/{cnj}", chave=CHAVE)
    assert resp404.status == 404
    erro = resp404.json()["erro"]
    assert erro["codigo"] == "nao_armazenado"
    assert "não comprova inexistência" in erro["mensagem"]

    # 4) remonta com um adaptador homologado (simulado) e pede atualização
    montagem.fechar()
    observacao = _observacao(cnj_normalizado)
    adaptador = AdaptadorFake(EstadoCobertura.COMPLETO_NO_ESCOPO, (observacao,))
    com_fonte = montar(caminho_banco, adaptadores={"fonte_fake": adaptador})
    try:
        cliente = ClienteTeste(com_fonte.app)
        resp = cliente.requisicao(
            "POST", f"/v1/processos/{cnj}/atualizacoes", corpo_json={}, chave=CHAVE
        )
        assert resp.status == 202
        id_atualizacao = resp.json()["id"]
        assert resp.json()["tipo"] == "atualizacao_cnj"

        assert rodar_ciclo(com_fonte.fila, com_fonte.banco, com_fonte.executor) == 1
        corpo = cliente.requisicao("GET", f"/v1/consultas/{id_atualizacao}", chave=CHAVE).json()
        assert corpo["estado"] == "concluida"
        assert corpo["cobertura_resumida"] == "completo_no_escopo"
        assert corpo["resultados"][0]["fonte"] == "fonte_fake"

        processo = cliente.requisicao("GET", f"/v1/processos/{cnj}", chave=CHAVE)
        assert processo.status == 200
        dados = processo.json()
        assert dados["total_observacoes"] == 1
        assert dados["observacoes"][0]["proveniencia"]["fonte"] == "fonte_fake"

        # 5) conferência Astrea com exportação sintética contendo o CNJ
        exportacao = tmp_path / "exportacao-astrea.csv"
        exportacao.write_text(
            "Número,Tipo\n" + f"{cnj},Processo\n" + f"{cnj_sintetico(seq=43)},Caso\n",
            encoding="utf-8",
        )
        resp_conf = cliente.requisicao(
            "POST",
            "/v1/conferencias/astrea",
            corpo_json={"caminho_arquivo": str(exportacao)},
            chave=CHAVE,
        )
        assert resp_conf.status == 200
        relatorio = resp_conf.json()
        assert relatorio["cadastrados"] == 1
        assert relatorio["entradas"][0]["cnj"] == cnj_normalizado
        assert relatorio["advertencia"]

        # 6) auditoria registrou as chamadas mutantes
        assert com_fonte.banco.auditoria.recentes(10)
    finally:
        com_fonte.fechar()
