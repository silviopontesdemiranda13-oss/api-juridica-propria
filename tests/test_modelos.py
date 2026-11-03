"""Testes dos modelos de domínio: hashes, identidade de partes e serialização."""
from __future__ import annotations

from datetime import datetime, timezone

from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.modelos import (
    ADVERTENCIA_CONFERENCIA,
    ChaveApiInfo,
    Evento,
    Observacao,
    Parte,
    Proveniencia,
    RelatorioConferencia,
    ResultadoConferencia,
    ResultadoFonte,
    VisaoJob,
    agora_utc,
    hash_de_conteudo,
    para_dict,
)
from uteis import cnj_sintetico


def _proveniencia() -> Proveniencia:
    return Proveniencia(fonte="datajud", coletado_em=agora_utc(), versao_adaptador="0.1.0")


def test_observacao_hash_estavel_e_sensivel():
    cnj = cnj_sintetico()
    a = Observacao.criar(cnj=cnj, tipo="capa", conteudo={"classe": "123"}, proveniencia=_proveniencia())
    b = Observacao.criar(cnj=cnj, tipo="capa", conteudo={"classe": "123"}, proveniencia=_proveniencia())
    assert a.hash_conteudo == b.hash_conteudo
    assert a.hash_conteudo == hash_de_conteudo(cnj, "capa", {"classe": "123"})

    outro_conteudo = Observacao.criar(cnj=cnj, tipo="capa", conteudo={"classe": "999"}, proveniencia=_proveniencia())
    outro_cnj = Observacao.criar(cnj=cnj_sintetico(seq=9), tipo="capa", conteudo={"classe": "123"}, proveniencia=_proveniencia())
    outro_tipo = Observacao.criar(cnj=cnj, tipo="publicacao", conteudo={"classe": "123"}, proveniencia=_proveniencia())
    assert a.hash_conteudo != outro_conteudo.hash_conteudo
    assert a.hash_conteudo != outro_cnj.hash_conteudo
    assert a.hash_conteudo != outro_tipo.hash_conteudo


def test_observacao_isola_conteudo_do_dict_original():
    base = {"classe": "123", "lista": [1, 2]}
    obs = Observacao.criar(cnj=cnj_sintetico(), tipo="capa", conteudo=base, proveniencia=_proveniencia())
    base["classe"] = "mutado"
    assert obs.conteudo["classe"] == "123"


def test_parte_documento_confirmado_somente_da_fonte_judicial():
    confirmada = Parte(nome="Empresa Alfa Ltda", documento="00000000000000", origem_documento="fonte_judicial")
    de_cadastro = Parte(nome="Empresa Alfa Ltda", documento="00000000000000", origem_documento="cadastro_externo")
    sem_documento = Parte(nome="Empresa Alfa Ltda", origem_documento="fonte_judicial")
    sem_origem = Parte(nome="Empresa Alfa Ltda", documento="00000000000000")
    nula = Parte(nome="Empresa Alfa Ltda")
    assert confirmada.documento_confirmado_na_fonte
    assert not de_cadastro.documento_confirmado_na_fonte
    assert not sem_documento.documento_confirmado_na_fonte
    assert not sem_origem.documento_confirmado_na_fonte
    assert not nula.documento_confirmado_na_fonte


def _visao_com(resultados: tuple[ResultadoFonte, ...]) -> VisaoJob:
    return VisaoJob(
        id="job-1",
        tipo="consulta_cnj",
        cnj=cnj_sintetico(),
        estado=EstadoExecucao.CONCLUIDA,
        criado_por="teste",
        criado_em=agora_utc(),
        resultados=resultados,
    )


def test_visao_job_cobertura_resumida():
    completo = ResultadoFonte(fonte="datajud", estado=EstadoCobertura.COMPLETO_NO_ESCOPO)
    indisponivel = ResultadoFonte(fonte="djen", estado=EstadoCobertura.INDISPONIVEL)
    nao_verificado = ResultadoFonte(fonte="astrea", estado=EstadoCobertura.NAO_VERIFICADO)
    assert _visao_com(()).cobertura_resumida is EstadoCobertura.NAO_VERIFICADO
    assert _visao_com((completo,)).cobertura_resumida is EstadoCobertura.COMPLETO_NO_ESCOPO
    assert _visao_com((completo, indisponivel)).cobertura_resumida is EstadoCobertura.PARCIAL
    assert _visao_com((completo, nao_verificado)).cobertura_resumida is EstadoCobertura.NAO_VERIFICADO


def test_para_dict_serializa_tipos_e_nao_inclui_propriedades():
    momento = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
    resultado = ResultadoFonte(fonte="datajud", estado=EstadoCobertura.COMPLETO_NO_ESCOPO)
    job = VisaoJob(
        id="j1",
        tipo="consulta_cnj",
        cnj=cnj_sintetico(),
        estado=EstadoExecucao.CONCLUIDA,
        criado_por="teste",
        criado_em=momento,
        resultados=(resultado,),
    )
    d = para_dict(job)
    assert d["estado"] == "concluida"
    assert d["criado_em"] == "2026-11-03T12:00:00+00:00"
    assert d["resultados"][0]["estado"] == "completo_no_escopo"
    assert "cobertura_resumida" not in d  # propriedade calculada: incluir à parte na resposta


def test_para_dict_converte_tuplas_em_listas():
    conf = ResultadoConferencia(cnj=cnj_sintetico(), status="cadastrado", ocorrencias=(2, 7))
    assert para_dict(conf)["ocorrencias"] == [2, 7]


def test_relatorio_conferencia_carrega_advertencia():
    rel = RelatorioConferencia(
        gerado_em=agora_utc(),
        caminho_arquivo="/tmp/x.csv",
        aba=None,
        escopo="aba1",
        total_esperados=1,
        cadastrados=1,
        nao_cadastrados=0,
        entradas_duplicadas=0,
        entradas_invalidas=0,
        entradas=(),
    )
    assert rel.advertencia == ADVERTENCIA_CONFERENCIA
    assert ADVERTENCIA_CONFERENCIA


def test_evento_criar_gera_id_unico_e_payload_vazio_por_padrao():
    a = Evento.criar(tipo="processo.atualizado", cnj=cnj_sintetico())
    b = Evento.criar(tipo="processo.atualizado", cnj=cnj_sintetico())
    assert a.id != b.id
    assert a.payload == {}


def test_chave_api_info_ativa():
    agora = agora_utc()
    ativa = ChaveApiInfo(id="1", nome="n", prefixo="ak_12345", hash_sha256="ab" * 32, criada_em=agora)
    revogada = ChaveApiInfo(id="2", nome="n", prefixo="ak_12345", hash_sha256="ab" * 32, criada_em=agora, revogada_em=agora)
    assert ativa.ativa
    assert not revogada.ativa
