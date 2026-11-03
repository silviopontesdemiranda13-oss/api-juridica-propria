"""Contrato offline da persistência, sempre com dados fictícios e SQLite temporário."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest

import api_juridica.store as store
from api_juridica.cnj import validar
from api_juridica.modelos import (
    ChaveApiInfo,
    Evento,
    Instancia,
    Observacao,
    Parte,
    Proveniencia,
    RegistroAuditoria,
)
from api_juridica.seguranca import hash_chave
from api_juridica.store import Banco, registrar_migracao
from uteis import cnj_sintetico


MOMENTO = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
CHAVE_FICTICIA = "ak_ficticia_0123456789abcdef"


def _cnj(seq: int = 1) -> str:
    """Normaliza exclusivamente um número produzido pelo gerador fictício."""
    return validar(cnj_sintetico(seq=seq)).normalizado


def _proveniencia() -> Proveniencia:
    """Produz proveniência fictícia com todos os campos preenchidos."""
    return Proveniencia(
        fonte="fonte_ficticia",
        coletado_em=MOMENTO,
        versao_adaptador="teste-1",
        id_externo="origem_ficticia",
        tribunal="TJ-FICTICIO",
        grau="1",
        janela_consulta="2026-01",
        cursor_paginacao="pagina_ficticia",
        atualizacao_origem_em=MOMENTO - timedelta(days=1),
        filtros={"z": "ação fictícia", "a": 1},
    )


def _observacao(seq: int = 1, instante: datetime = MOMENTO) -> Observacao:
    """Produz uma observação inteiramente sintética."""
    return Observacao.criar(
        cnj=_cnj(seq),
        tipo="capa",
        conteudo={"z": "Empresa Alfa Ltda", "a": "Ação fictícia"},
        proveniencia=_proveniencia(),
        criado_em=instante,
    )


def _instancia() -> Instancia:
    """Produz uma instância sem identificadores reais."""
    return Instancia(
        fonte="fonte_ficticia",
        tribunal="TJ-FICTICIO",
        grau="1",
        sistema="sistema_ficticio",
        id_origem="origem_ficticia",
        primeiro_registro=MOMENTO,
    )


def _parte() -> Parte:
    """Produz parte sem CPF, CNPJ ou documento real."""
    return Parte(
        nome="Empresa Alfa Ltda",
        polo="ativo",
        documento="DOCUMENTO-FICTICIO",
        origem_documento="fonte_judicial",
        advogados=("Advogada Fictícia Alfa", "Advogado Fictício Beta"),
    )


@pytest.fixture
def banco(tmp_path: Path) -> Iterator[Banco]:
    """Fecha a conexão mesmo se o teste falhar."""
    instancia = Banco(tmp_path / "base.sqlite3")
    try:
        yield instancia
    finally:
        instancia.fechar()


@pytest.fixture
def migracoes_isoladas(monkeypatch: pytest.MonkeyPatch) -> None:
    """Impede que migrações fictícias contaminem outros testes ou módulos."""
    monkeypatch.setattr(store, "_MIGRACOES", dict(store._MIGRACOES))


def test_criacao_configura_sqlite_e_tabelas(banco: Banco, tmp_path: Path) -> None:
    assert (tmp_path / "base.sqlite3").is_file()
    # PRAGMAs de conexão não podem ser verificados abrindo outra conexão.
    assert banco._conexao.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert banco._conexao.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert banco._conexao.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        tabelas = {linha[0] for linha in leitura.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        assert {
            "_migracoes", "observacoes", "instancias", "partes", "eventos_outbox",
            "entregas_webhook", "chaves_api", "auditoria",
        } <= tabelas
        migracoes = leitura.execute("SELECT versao, aplicada_em FROM _migracoes").fetchall()
    # O registro de migrações é extensível (jobs e módulos futuros registram as
    # suas): o que este teste fixa é que a migração do núcleo é a primeira, as
    # demais vêm depois, em ordem, cada uma exatamente uma vez.
    versoes = [linha[0] for linha in migracoes]
    assert versoes[0] == 1
    assert versoes == sorted(set(versoes))
    assert datetime.fromisoformat(migracoes[0][1]).utcoffset() is not None


def test_fechar_e_idempotente(banco: Banco) -> None:
    banco.fechar()
    banco.fechar()
    with pytest.raises(sqlite3.ProgrammingError):
        banco.observacoes.contar()


def test_contexto_fecha_conexao_mesmo_na_excecao(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="falha fictícia"):
        with Banco(str(tmp_path / "contexto.sqlite3")) as instancia:
            instancia.observacoes.adicionar(_observacao())
            raise RuntimeError("falha fictícia")
    with pytest.raises(sqlite3.ProgrammingError):
        instancia.observacoes.contar()
    with Banco(tmp_path / "contexto.sqlite3") as reaberto:
        assert reaberto.observacoes.contar() == 1


def test_reabertura_preserva_todos_os_repositorios(tmp_path: Path) -> None:
    caminho = tmp_path / "persistente.sqlite3"
    observacao, proveniencia, parte, instancia = _observacao(), _proveniencia(), _parte(), _instancia()
    evento = Evento.criar("alteracao_ficticia", _cnj(), {"nome": "Empresa Alfa Ltda"}, MOMENTO)
    with Banco(caminho) as original:
        original.observacoes.adicionar(observacao)
        original.processos.registrar_instancia(_cnj(), instancia)
        original.partes.registrar(_cnj(), parte, proveniencia)
        original.eventos.enfileirar(evento)
        original.eventos.registrar_falha(evento.id, "falha fictícia", MOMENTO)
        original.entregas.registrar(evento.id, "https://webhook.invalid/ficticio", 503, False, 1, "indisponível", MOMENTO)
        chave = original.chaves.criar(CHAVE_FICTICIA, "Integração fictícia", MOMENTO)
        original.auditoria.registrar("teste_ficticio", "ator_ficticio", {"origem": "teste"}, MOMENTO)
    with Banco(str(caminho)) as reaberto:
        assert reaberto.observacoes.por_cnj(_cnj()) == [observacao]
        assert reaberto.processos.instancias(_cnj()) == [instancia]
        assert reaberto.partes.por_cnj(_cnj()) == [(parte, proveniencia)]
        assert reaberto.eventos.obter(evento.id) == evento
        assert reaberto.eventos.pendentes() == [evento]
        assert reaberto.entregas.historico(evento.id)[0]["status_http"] == 503
        assert reaberto.chaves.validar(CHAVE_FICTICIA) == chave
        assert reaberto.auditoria.recentes()[0].detalhes == {"origem": "teste"}


def test_transacao_commit_e_visivel_em_outra_conexao(banco: Banco, tmp_path: Path) -> None:
    evento = Evento.criar("teste_ficticio", _cnj(), criado_em=MOMENTO)
    with banco.transacao():
        banco.observacoes.adicionar(_observacao())
        banco.eventos.enfileirar(evento)
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        assert leitura.execute("SELECT COUNT(*) FROM observacoes").fetchone()[0] == 1
        assert leitura.execute("SELECT COUNT(*) FROM eventos_outbox").fetchone()[0] == 1


def test_transacao_rollback_atomico_repropaga_excecao(banco: Banco, tmp_path: Path) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    erro = RuntimeError("interrupção fictícia")
    with pytest.raises(RuntimeError) as capturada:
        with banco.transacao():
            banco.observacoes.adicionar(_observacao())
            banco.eventos.enfileirar(evento)
            raise erro
    assert capturada.value is erro
    assert banco.observacoes.contar() == 0
    assert banco.eventos.obter(evento.id) is None
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        assert leitura.execute("SELECT COUNT(*) FROM observacoes").fetchone()[0] == 0
    banco.observacoes.adicionar(_observacao())
    assert banco.observacoes.contar() == 1


def test_transacao_reserva_escrita_com_begin_immediate(banco: Banco, tmp_path: Path) -> None:
    concorrente = sqlite3.connect(tmp_path / "base.sqlite3", timeout=0)
    try:
        with banco.transacao():
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                concorrente.execute("BEGIN IMMEDIATE")
    finally:
        concorrente.close()


def test_observacao_round_trip_com_proveniencia_completa(banco: Banco) -> None:
    observacao = _observacao()
    banco.observacoes.adicionar(observacao)
    assert banco.observacoes.por_cnj(_cnj()) == [observacao]
    assert banco.observacoes.por_cnj(_cnj(99)) == []


def test_observacao_idempotente_por_conteudo_e_fonte(banco: Banco) -> None:
    observacao = _observacao()
    banco.observacoes.adicionar(observacao)
    banco.observacoes.adicionar(observacao)
    banco.observacoes.adicionar(replace(observacao, id="id_ficticio_alternativo", criado_em=MOMENTO + timedelta(days=1)))
    assert banco.observacoes.contar() == 1
    assert banco.observacoes.por_cnj(_cnj()) == [observacao]


def test_observacoes_distinguem_componentes_da_identidade(banco: Banco) -> None:
    base = _observacao()
    variantes = [
        _observacao(seq=2),
        Observacao.criar(base.cnj, "publicacao", base.conteudo, base.proveniencia, MOMENTO),
        Observacao.criar(base.cnj, base.tipo, {"classe": "Outra fictícia"}, base.proveniencia, MOMENTO),
        Observacao.criar(base.cnj, base.tipo, base.conteudo, replace(base.proveniencia, fonte="outra_fonte_ficticia"), MOMENTO),
    ]
    for observacao in [base, *variantes]:
        banco.observacoes.adicionar(observacao)
    assert banco.observacoes.contar() == len(variantes) + 1


def test_observacoes_ordenam_instantes_com_offsets_diferentes(banco: Banco) -> None:
    cedo = _observacao(1, MOMENTO.replace(hour=13, tzinfo=timezone(timedelta(hours=3))))
    meio = replace(_observacao(), id="obs_meio_ficticia", hash_conteudo="hash_meio_ficticio")
    tarde = replace(_observacao(1, MOMENTO + timedelta(hours=1)), id="obs_tarde_ficticia", hash_conteudo="hash_tarde_ficticio")
    for observacao in [tarde, meio, cedo]:
        banco.observacoes.adicionar(observacao)
    assert banco.observacoes.por_cnj(_cnj()) == [cedo, meio, tarde]


@pytest.mark.parametrize("campo", ["criado_em", "coletado_em", "atualizacao_origem_em"])
def test_observacao_recusa_data_naive_sem_persistir(banco: Banco, campo: str) -> None:
    observacao = _observacao()
    naive = MOMENTO.replace(tzinfo=None)
    if campo == "criado_em":
        observacao = replace(observacao, criado_em=naive)
    else:
        observacao = replace(observacao, proveniencia=replace(observacao.proveniencia, **{campo: naive}))
    with pytest.raises(ValueError, match="timezone"):
        banco.observacoes.adicionar(observacao)
    assert banco.observacoes.contar() == 0


def test_json_persistido_e_ordenado_sem_escape_de_acentos(banco: Banco, tmp_path: Path) -> None:
    observacao = _observacao()
    banco.observacoes.adicionar(observacao)
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        conteudo, proveniencia = leitura.execute("SELECT conteudo_json, proveniencia_json FROM observacoes").fetchone()
    assert conteudo == json.dumps(observacao.conteudo, sort_keys=True, ensure_ascii=False)
    assert "Ação fictícia" in conteudo
    assert "ação fictícia" in proveniencia
    assert proveniencia == json.dumps(json.loads(proveniencia), sort_keys=True, ensure_ascii=False)


def test_conteudo_nao_serializavel_gera_excecao(banco: Banco) -> None:
    observacao = replace(_observacao(), conteudo={"invalido": object()})
    with pytest.raises(TypeError):
        banco.observacoes.adicionar(observacao)
    assert banco.observacoes.contar() == 0


def test_instancia_round_trip_e_idempotencia_preservam_primeiro_registro(banco: Banco) -> None:
    instancia = _instancia()
    banco.processos.registrar_instancia(_cnj(), instancia)
    banco.processos.registrar_instancia(_cnj(), replace(instancia, primeiro_registro=MOMENTO + timedelta(days=1)))
    assert banco.processos.instancias(_cnj()) == [instancia]
    assert banco.processos.instancias(_cnj(99)) == []


def test_instancia_com_campos_nulos_tambem_e_idempotente(banco: Banco) -> None:
    instancia = Instancia(fonte="fonte_ficticia")
    banco.processos.registrar_instancia(_cnj(), instancia)
    banco.processos.registrar_instancia(_cnj(), instancia)
    assert banco.processos.instancias(_cnj()) == [instancia]


@pytest.mark.parametrize("campo", ["fonte", "tribunal", "grau", "sistema", "id_origem"])
def test_instancias_distinguem_componentes_da_identidade(banco: Banco, campo: str) -> None:
    base = _instancia()
    outra = replace(base, **{campo: "outro_valor_ficticio"})
    banco.processos.registrar_instancia(_cnj(), base)
    banco.processos.registrar_instancia(_cnj(), outra)
    assert banco.processos.instancias(_cnj()) == [base, outra]


def test_instancias_nao_confundem_null_com_texto_vazio(banco: Banco) -> None:
    base = Instancia(fonte="fonte_ficticia")
    variantes = [replace(base, **{campo: ""}) for campo in ["tribunal", "grau", "sistema", "id_origem"]]
    for instancia in [base, *variantes, base, *variantes]:
        banco.processos.registrar_instancia(_cnj(), instancia)
    assert banco.processos.instancias(_cnj()) == [base, *variantes]


def test_instancia_recusa_primeiro_registro_naive(banco: Banco) -> None:
    with pytest.raises(ValueError, match="timezone"):
        banco.processos.registrar_instancia(_cnj(), replace(_instancia(), primeiro_registro=MOMENTO.replace(tzinfo=None)))
    assert banco.processos.cnjs_conhecidos() == []


def test_cnjs_conhecidos_uniao_ordenada_inclui_so_observacao(banco: Banco) -> None:
    assert banco.processos.cnjs_conhecidos() == []
    assert banco.processos.contar_cnjs() == 0
    banco.observacoes.adicionar(_observacao(3))
    banco.observacoes.adicionar(_observacao(1))
    banco.processos.registrar_instancia(_cnj(2), _instancia())
    banco.processos.registrar_instancia(_cnj(1), _instancia())
    banco.processos.registrar_instancia(_cnj(1), replace(_instancia(), grau="2"))
    esperados = sorted({_cnj(1), _cnj(2), _cnj(3)})
    assert banco.processos.cnjs_conhecidos() == esperados
    assert banco.processos.contar_cnjs() == len(esperados)


def test_parte_round_trip_e_idempotencia_preservam_primeira_proveniencia(banco: Banco) -> None:
    parte, proveniencia = _parte(), _proveniencia()
    banco.partes.registrar(_cnj(), parte, proveniencia)
    banco.partes.registrar(_cnj(), replace(parte, advogados=("Outro Advogado Fictício",)), replace(proveniencia, fonte="outra_fonte_ficticia"))
    assert banco.partes.por_cnj(_cnj()) == [(parte, proveniencia)]
    assert banco.partes.por_cnj(_cnj(99)) == []


def test_parte_com_campos_nulos_tambem_e_idempotente(banco: Banco) -> None:
    parte, proveniencia = Parte("Empresa Alfa Ltda"), _proveniencia()
    banco.partes.registrar(_cnj(), parte, proveniencia)
    banco.partes.registrar(_cnj(), parte, proveniencia)
    assert banco.partes.por_cnj(_cnj()) == [(parte, proveniencia)]


@pytest.mark.parametrize(("campo", "valor"), [
    ("nome", "Empresa Beta Ltda"), ("polo", "passivo"),
    ("documento", "OUTRO-DOCUMENTO-FICTICIO"), ("origem_documento", "inferencia"),
])
def test_partes_distinguem_componentes_da_identidade(banco: Banco, campo: str, valor: str) -> None:
    base, proveniencia = _parte(), _proveniencia()
    outra = replace(base, **{campo: valor})
    banco.partes.registrar(_cnj(), base, proveniencia)
    banco.partes.registrar(_cnj(), outra, proveniencia)
    banco.partes.registrar(_cnj(2), base, proveniencia)
    assert banco.partes.por_cnj(_cnj()) == [(base, proveniencia), (outra, proveniencia)]
    assert banco.partes.por_cnj(_cnj(2)) == [(base, proveniencia)]


def test_partes_nao_confundem_null_com_texto_vazio(banco: Banco) -> None:
    base, proveniencia = Parte("Empresa Alfa Ltda"), _proveniencia()
    variantes = [replace(base, **{campo: ""}) for campo in ["polo", "documento", "origem_documento"]]
    for parte in [base, *variantes, base, *variantes]:
        banco.partes.registrar(_cnj(), parte, proveniencia)
    assert banco.partes.por_cnj(_cnj()) == [(parte, proveniencia) for parte in [base, *variantes]]


@pytest.mark.parametrize("campo", ["coletado_em", "atualizacao_origem_em"])
def test_parte_recusa_proveniencia_naive(banco: Banco, campo: str) -> None:
    proveniencia = replace(_proveniencia(), **{campo: MOMENTO.replace(tzinfo=None)})
    with pytest.raises(ValueError, match="timezone"):
        banco.partes.registrar(_cnj(), _parte(), proveniencia)
    assert banco.partes.por_cnj(_cnj()) == []


def test_evento_round_trip_entrega_remove_apenas_dos_pendentes(banco: Banco) -> None:
    evento = Evento.criar("alteracao_ficticia", _cnj(), {"z": "ação", "a": 1}, MOMENTO)
    banco.eventos.enfileirar(evento)
    assert banco.eventos.obter(evento.id) == evento
    assert banco.eventos.obter("evento_inexistente_ficticio") is None
    assert banco.eventos.pendentes() == [evento]
    banco.eventos.marcar_entregue(evento.id, MOMENTO + timedelta(minutes=1))
    assert banco.eventos.pendentes() == []
    assert banco.eventos.obter(evento.id) == evento


def test_eventos_ordenam_instantes_e_respeitam_limite(banco: Banco) -> None:
    cedo = Evento.criar("cedo_ficticio", criado_em=MOMENTO.replace(hour=13, tzinfo=timezone(timedelta(hours=3))))
    meio = Evento.criar("meio_ficticio", criado_em=MOMENTO)
    tarde = Evento.criar("tarde_ficticio", criado_em=MOMENTO + timedelta(hours=1))
    for evento in [tarde, meio, cedo]:
        banco.eventos.enfileirar(evento)
    assert banco.eventos.pendentes(2) == [cedo, meio]
    assert banco.eventos.pendentes(0) == []
    assert banco.eventos.pendentes() == [cedo, meio, tarde]
    assert banco.eventos.obter(cedo.id).cnj is None


def test_falha_incrementa_tentativas_sem_apagar_ou_entregar(banco: Banco, tmp_path: Path) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    banco.eventos.registrar_falha(evento.id, "primeira falha fictícia", MOMENTO)
    banco.eventos.registrar_falha(evento.id, "segunda falha fictícia", MOMENTO + timedelta(minutes=1))
    assert banco.eventos.pendentes() == [evento]
    assert banco.eventos.obter(evento.id) == evento
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        linha = leitura.execute("SELECT entregas_tentativas, ultimo_erro, entregue_em FROM eventos_outbox WHERE id = ?", (evento.id,)).fetchone()
    assert linha == (2, "segunda falha fictícia", None)


def test_evento_duplicado_nao_e_descartado_silenciosamente(banco: Banco) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    with pytest.raises(sqlite3.IntegrityError):
        banco.eventos.enfileirar(evento)
    assert banco.eventos.pendentes() == [evento]


@pytest.mark.parametrize("operacao", ["enfileirar", "marcar_entregue", "registrar_falha"])
def test_eventos_recusam_data_naive(banco: Banco, operacao: str) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    naive = MOMENTO.replace(tzinfo=None)
    if operacao != "enfileirar":
        banco.eventos.enfileirar(evento)
    with pytest.raises(ValueError, match="timezone"):
        if operacao == "enfileirar":
            banco.eventos.enfileirar(replace(evento, criado_em=naive))
        elif operacao == "marcar_entregue":
            banco.eventos.marcar_entregue(evento.id, naive)
        else:
            banco.eventos.registrar_falha(evento.id, "falha fictícia", naive)


@pytest.mark.parametrize("operacao", ["marcar_entregue", "registrar_falha"])
def test_atualizar_evento_inexistente_gera_erro_explicito(banco: Banco, operacao: str) -> None:
    with pytest.raises(KeyError):
        if operacao == "marcar_entregue":
            banco.eventos.marcar_entregue("evento_inexistente_ficticio", MOMENTO)
        else:
            banco.eventos.registrar_falha("evento_inexistente_ficticio", "falha fictícia", MOMENTO)


def test_entregas_historico_ordena_por_instante_e_tentativa(banco: Banco) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    destino = "https://webhook.invalid/ficticio"
    banco.entregas.registrar(evento.id, destino, 200, True, 2, None, MOMENTO)
    banco.entregas.registrar(evento.id, destino, 503, False, 1, "falha fictícia", MOMENTO)
    historico = banco.entregas.historico(evento.id)
    assert [item["tentativa"] for item in historico] == [1, 2]
    assert [item["status_http"] for item in historico] == [503, 200]
    assert [item["sucesso"] for item in historico] == [False, True]
    assert all(isinstance(item["sucesso"], bool) for item in historico)
    assert all(item["evento_id"] == evento.id and item["destino_url"] == destino for item in historico)
    assert all(item["em"] == MOMENTO for item in historico)
    assert [item["detalhe"] for item in historico] == ["falha fictícia", None]
    assert banco.entregas.historico("evento_inexistente_ficticio") == []


def test_entregas_ordem_temporal_precede_numero_da_tentativa(banco: Banco) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    cedo = MOMENTO.replace(hour=13, tzinfo=timezone(timedelta(hours=3)))
    banco.entregas.registrar(evento.id, "https://webhook.invalid/ficticio", None, False, 1, "falha fictícia", MOMENTO)
    banco.entregas.registrar(evento.id, "https://webhook.invalid/ficticio", None, False, 2, "falha fictícia", cedo)
    assert [item["tentativa"] for item in banco.entregas.historico(evento.id)] == [2, 1]


def test_entrega_sem_momento_usa_data_aware_e_status_nulo(banco: Banco) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    banco.entregas.registrar(evento.id, "https://webhook.invalid/ficticio", None, False, 1, "falha fictícia")
    entrega = banco.entregas.historico(evento.id)[0]
    assert entrega["status_http"] is None
    assert entrega["em"].utcoffset() is not None


def test_entrega_para_evento_inexistente_falha_por_integridade(banco: Banco) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        banco.entregas.registrar("evento_inexistente_ficticio", "https://webhook.invalid/ficticio", None, False, 1, "falha fictícia", MOMENTO)


def test_entrega_recusa_data_naive(banco: Banco) -> None:
    evento = Evento.criar("teste_ficticio", criado_em=MOMENTO)
    banco.eventos.enfileirar(evento)
    with pytest.raises(ValueError, match="timezone"):
        banco.entregas.registrar(evento.id, "https://webhook.invalid/ficticio", None, False, 1, None, MOMENTO.replace(tzinfo=None))
    assert banco.entregas.historico(evento.id) == []


def test_chave_round_trip_metadados_sem_texto_plano(banco: Banco, tmp_path: Path) -> None:
    info = banco.chaves.criar(CHAVE_FICTICIA, "Integração fictícia", MOMENTO)
    assert isinstance(info, ChaveApiInfo)
    assert UUID(hex=info.id).version == 4
    assert info.nome == "Integração fictícia"
    assert info.prefixo == CHAVE_FICTICIA[:8]
    assert info.hash_sha256 == hash_chave(CHAVE_FICTICIA)
    assert info.hash_sha256 != CHAVE_FICTICIA
    assert info.criada_em == MOMENTO
    assert info.ativa
    assert banco.chaves.validar(CHAVE_FICTICIA) == info
    assert banco.chaves.validar("ak_errada_ficticia_0123456789") is None
    assert banco.chaves.listar() == [info]
    assert CHAVE_FICTICIA not in repr(banco.chaves.listar())
    with closing(sqlite3.connect(tmp_path / "base.sqlite3")) as leitura:
        linha = leitura.execute("SELECT * FROM chaves_api").fetchone()
    assert CHAVE_FICTICIA not in linha
    for arquivo in tmp_path.glob("base.sqlite3*"):
        assert CHAVE_FICTICIA.encode() not in arquivo.read_bytes()


def test_revogacao_e_persistente_e_idempotente(banco: Banco, tmp_path: Path) -> None:
    info = banco.chaves.criar(CHAVE_FICTICIA, "Integração fictícia")
    assert info.criada_em.utcoffset() is not None
    assert banco.chaves.revogar(info.id) is True
    assert banco.chaves.validar(CHAVE_FICTICIA) is None
    revogada = banco.chaves.listar()[0]
    assert not revogada.ativa
    assert revogada.revogada_em.utcoffset() is not None
    assert banco.chaves.revogar(info.id) is False
    assert banco.chaves.revogar("chave_inexistente_ficticia") is False
    assert banco.chaves.listar()[0].revogada_em == revogada.revogada_em
    banco.fechar()
    with Banco(tmp_path / "base.sqlite3") as reaberto:
        assert reaberto.chaves.validar(CHAVE_FICTICIA) is None
        assert reaberto.chaves.listar() == [revogada]


@pytest.mark.parametrize("chave", ["", "curta_ficticia", "123456789012345", "ak_ficticia com_espaco", "ak_ficticia_0123456789 ", "ak_ficticia_012345\t6789"])
def test_chave_curta_ou_com_espaco_e_recusada(banco: Banco, chave: str) -> None:
    with pytest.raises(ValueError):
        banco.chaves.criar(chave, "Integração fictícia")
    assert banco.chaves.listar() == []


def test_chave_com_dezesseis_caracteres_e_aceita(banco: Banco) -> None:
    chave = "ficticia123456789"
    info = banco.chaves.criar(chave, "Integração fictícia", MOMENTO)
    assert banco.chaves.validar(chave) == info


def test_chave_duplicada_falha_explicitamente(banco: Banco) -> None:
    banco.chaves.criar(CHAVE_FICTICIA, "Integração fictícia", MOMENTO)
    with pytest.raises(sqlite3.IntegrityError):
        banco.chaves.criar(CHAVE_FICTICIA, "Outra integração fictícia", MOMENTO)
    assert len(banco.chaves.listar()) == 1


def test_chave_recusa_data_naive(banco: Banco) -> None:
    with pytest.raises(ValueError, match="timezone"):
        banco.chaves.criar(CHAVE_FICTICIA, "Integração fictícia", MOMENTO.replace(tzinfo=None))
    assert banco.chaves.listar() == []


def test_auditoria_recentes_primeiro_com_limite_e_detalhes(banco: Banco) -> None:
    cedo = MOMENTO.replace(hour=13, tzinfo=timezone(timedelta(hours=3)))
    banco.auditoria.registrar("meio_ficticio", "ator_ficticio", {"z": "ação", "a": 1}, MOMENTO)
    banco.auditoria.registrar("tarde_ficticio", "ator_ficticio", em=MOMENTO + timedelta(hours=1))
    banco.auditoria.registrar("cedo_ficticio", "ator_ficticio", em=cedo)
    recentes = banco.auditoria.recentes()
    assert all(isinstance(item, RegistroAuditoria) for item in recentes)
    assert [item.acao for item in recentes] == ["tarde_ficticio", "meio_ficticio", "cedo_ficticio"]
    assert recentes[1].detalhes == {"z": "ação", "a": 1}
    assert recentes[0].detalhes == {}
    assert recentes[0].ator == "ator_ficticio"
    assert all(item.em.utcoffset() is not None for item in recentes)
    assert banco.auditoria.recentes(1) == recentes[:1]
    assert banco.auditoria.recentes(0) == []


def test_auditoria_momento_padrao_e_aware(banco: Banco) -> None:
    banco.auditoria.registrar("teste_ficticio", "ator_ficticio")
    registro = banco.auditoria.recentes()[0]
    assert registro.em.utcoffset() is not None
    assert registro.detalhes == {}


def test_auditoria_recusa_data_naive(banco: Banco) -> None:
    with pytest.raises(ValueError, match="timezone"):
        banco.auditoria.registrar("teste_ficticio", "ator_ficticio", em=MOMENTO.replace(tzinfo=None))
    assert banco.auditoria.recentes() == []


@pytest.mark.parametrize("repositorio", ["eventos", "auditoria"])
def test_limite_negativo_falha_em_vez_de_remover_limite(banco: Banco, repositorio: str) -> None:
    with pytest.raises(ValueError):
        if repositorio == "eventos":
            banco.eventos.pendentes(-1)
        else:
            banco.auditoria.recentes(-1)


def test_migracao_duplicada_e_recusada() -> None:
    with pytest.raises(ValueError):
        registrar_migracao(1, "SELECT 1;")


def test_migracoes_futuras_aplicam_em_ordem_exatamente_uma_vez(tmp_path: Path, migracoes_isoladas: None) -> None:
    registrar_migracao(102, "INSERT INTO migracao_ficticia(valor) SELECT MAX(valor) + 1 FROM migracao_ficticia;")
    registrar_migracao(100, "CREATE TABLE migracao_ficticia (valor INTEGER NOT NULL); INSERT INTO migracao_ficticia VALUES (1);")
    registrar_migracao(101, "INSERT INTO migracao_ficticia(valor) SELECT MAX(valor) + 1 FROM migracao_ficticia;")
    caminho = tmp_path / "migracoes.sqlite3"
    with Banco(caminho):
        pass
    with Banco(caminho):
        pass
    with closing(sqlite3.connect(caminho)) as leitura:
        assert leitura.execute("SELECT valor FROM migracao_ficticia ORDER BY valor").fetchall() == [(1,), (2,), (3,)]
        aplicadas = leitura.execute("SELECT versao, aplicada_em FROM _migracoes ORDER BY versao").fetchall()
    versoes = [linha[0] for linha in aplicadas]
    assert {1, 100, 101, 102} <= set(versoes)
    assert versoes == sorted(set(versoes))  # cada versão aplicada exatamente uma vez, em ordem
    assert all(datetime.fromisoformat(linha[1]).utcoffset() is not None for linha in aplicadas)


def test_migracao_preserva_sql_com_ponto_e_virgula_e_trigger(tmp_path: Path, migracoes_isoladas: None) -> None:
    registrar_migracao(100, """
        CREATE TABLE origem_ficticia (texto TEXT);
        CREATE TABLE destino_ficticio (texto TEXT);
        CREATE TRIGGER copiar_ficticio AFTER INSERT ON origem_ficticia
        BEGIN
            INSERT INTO destino_ficticio VALUES (NEW.texto);
            INSERT INTO destino_ficticio VALUES ('outro; texto fictício');
        END;
        INSERT INTO origem_ficticia VALUES ('texto; fictício');
        -- comentário final; sem instrução
    """)
    caminho = tmp_path / "migracao_trigger.sqlite3"
    with Banco(caminho):
        pass
    with closing(sqlite3.connect(caminho)) as leitura:
        assert leitura.execute("SELECT texto FROM destino_ficticio ORDER BY rowid").fetchall() == [
            ("texto; fictício",), ("outro; texto fictício",),
        ]


def test_migracao_com_falha_faz_rollback_e_nao_e_marcada(tmp_path: Path, migracoes_isoladas: None) -> None:
    registrar_migracao(100, "CREATE TABLE migracao_incompleta (valor INTEGER); INSERT INTO tabela_inexistente_ficticia VALUES (1);")
    caminho = tmp_path / "migracao_falha.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        Banco(caminho)
    with closing(sqlite3.connect(caminho)) as leitura:
        assert leitura.execute("SELECT name FROM sqlite_master WHERE name = 'migracao_incompleta'").fetchall() == []
        versoes = [linha[0] for linha in leitura.execute("SELECT versao FROM _migracoes").fetchall()]
        assert 100 not in versoes  # a migração que falhou não foi marcada
        assert 1 in versoes
    with pytest.raises(sqlite3.OperationalError):
        Banco(caminho)


def test_backup_reaberto_contem_dados_inclusive_wal(banco: Banco, tmp_path: Path) -> None:
    observacao = _observacao()
    evento = Evento.criar("teste_ficticio", _cnj(), criado_em=MOMENTO)
    banco.observacoes.adicionar(observacao)
    banco.eventos.enfileirar(evento)
    destino = tmp_path / "backup.sqlite3"
    banco.exportar_backup(destino)
    with Banco(destino) as copia:
        assert copia.observacoes.por_cnj(_cnj()) == [observacao]
        assert copia.eventos.obter(evento.id) == evento
    assert banco.observacoes.contar() == 1


def test_backup_nunca_sobrescreve_destino_existente(banco: Banco, tmp_path: Path) -> None:
    destino = tmp_path / "backup_existente.sqlite3"
    marcador = b"CONTEUDO FICTICIO QUE NAO PODE SER SOBRESCRITO"
    destino.write_bytes(marcador)
    with pytest.raises(FileExistsError):
        banco.exportar_backup(str(destino))
    assert destino.read_bytes() == marcador


def test_backup_recusa_transacao_ativa_sem_commit_implicito(banco: Banco, tmp_path: Path) -> None:
    destino = tmp_path / "backup_durante_transacao.sqlite3"
    with banco.transacao():
        banco.observacoes.adicionar(_observacao())
        with pytest.raises(ValueError):
            banco.exportar_backup(destino)
    assert not destino.exists()
    assert banco.observacoes.contar() == 1
