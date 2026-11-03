"""Persistência SQLite local, com proveniência e transações explícitas.

CNJs são chaves opacas já normalizadas (20 dígitos). Validar e normalizar o
CNJ é responsabilidade de quem insere, não desta camada. Datas exigem timezone
e são persistidas em UTC, como TEXT ISO 8601 com precisão de microssegundos.
Erros de SQLite e de serialização são propagados, nunca convertidos em vazio.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Any
from uuid import uuid4

from .modelos import (
    ChaveApiInfo,
    Evento,
    Instancia,
    Observacao,
    Parte,
    Proveniencia,
    RegistroAuditoria,
)
from .seguranca import hash_chave, verificar_hash

__all__ = ["Banco", "registrar_migracao"]

_LOG = logging.getLogger(__name__)
_MIGRACOES: dict[int, str] = {}


def registrar_migracao(versao: int, sql: str) -> None:
    """Registra SQL de uma versão única, sem comandos de controle transacional."""
    if versao in _MIGRACOES:
        raise ValueError(f"Migração já registrada: {versao}")
    _MIGRACOES[versao] = sql


registrar_migracao(1, """
    CREATE TABLE observacoes (
        id TEXT PRIMARY KEY NOT NULL,
        cnj TEXT NOT NULL,
        tipo TEXT NOT NULL,
        conteudo_json TEXT NOT NULL,
        proveniencia_json TEXT NOT NULL,
        hash_conteudo TEXT NOT NULL,
        fonte TEXT NOT NULL,
        criado_em TEXT NOT NULL,
        UNIQUE (cnj, tipo, hash_conteudo, fonte)
    );
    CREATE INDEX observacoes_por_cnj ON observacoes (cnj, criado_em);

    CREATE TABLE instancias (
        id INTEGER PRIMARY KEY,
        cnj TEXT NOT NULL,
        fonte TEXT NOT NULL,
        tribunal TEXT,
        grau TEXT,
        sistema TEXT,
        id_origem TEXT,
        primeiro_registro TEXT
    );
    CREATE UNIQUE INDEX instancias_identidade ON instancias (
        cnj, fonte,
        (grau IS NULL), COALESCE(grau, ''),
        (tribunal IS NULL), COALESCE(tribunal, ''),
        (sistema IS NULL), COALESCE(sistema, ''),
        (id_origem IS NULL), COALESCE(id_origem, '')
    );

    CREATE TABLE partes (
        id INTEGER PRIMARY KEY,
        cnj TEXT NOT NULL,
        nome TEXT NOT NULL,
        polo TEXT,
        documento TEXT,
        origem_documento TEXT,
        advogados_json TEXT NOT NULL,
        proveniencia_json TEXT NOT NULL
    );
    CREATE UNIQUE INDEX partes_identidade ON partes (
        cnj, nome,
        (polo IS NULL), COALESCE(polo, ''),
        (documento IS NULL), COALESCE(documento, ''),
        (origem_documento IS NULL), COALESCE(origem_documento, '')
    );

    CREATE TABLE eventos_outbox (
        id TEXT PRIMARY KEY NOT NULL,
        tipo TEXT NOT NULL,
        cnj TEXT,
        payload_json TEXT NOT NULL,
        criado_em TEXT NOT NULL,
        entregue_em TEXT,
        entregas_tentativas INTEGER NOT NULL DEFAULT 0,
        ultimo_erro TEXT,
        ultima_tentativa_em TEXT
    );
    CREATE INDEX eventos_pendentes ON eventos_outbox (criado_em)
        WHERE entregue_em IS NULL;

    CREATE TABLE entregas_webhook (
        id INTEGER PRIMARY KEY,
        evento_id TEXT NOT NULL REFERENCES eventos_outbox(id),
        destino_url TEXT NOT NULL,
        status_http INTEGER,
        sucesso INTEGER NOT NULL CHECK (sucesso IN (0, 1)),
        tentativa INTEGER NOT NULL,
        detalhe TEXT,
        em TEXT NOT NULL
    );
    CREATE INDEX entregas_por_evento ON entregas_webhook (evento_id, em, tentativa);

    CREATE TABLE chaves_api (
        id TEXT PRIMARY KEY NOT NULL,
        nome TEXT NOT NULL,
        prefixo TEXT NOT NULL,
        hash_sha256 TEXT NOT NULL UNIQUE,
        criada_em TEXT NOT NULL,
        revogada_em TEXT
    );

    CREATE TABLE auditoria (
        id TEXT PRIMARY KEY NOT NULL,
        acao TEXT NOT NULL,
        ator TEXT NOT NULL,
        detalhes_json TEXT NOT NULL,
        em TEXT NOT NULL
    );
    CREATE INDEX auditoria_por_momento ON auditoria (em);
""")


def _data_para_texto(valor: datetime) -> str:
    """Recusa datas ingênuas e normaliza instantes para ordenação textual UTC."""
    if not isinstance(valor, datetime) or valor.tzinfo is None or valor.utcoffset() is None:
        raise ValueError("Data deve ser datetime com timezone explícito.")
    return valor.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _data_opcional_para_texto(valor: datetime | None) -> str | None:
    """Serializa uma data opcional sem inventar um instante."""
    return None if valor is None else _data_para_texto(valor)


def _data_do_texto(valor: str) -> datetime:
    """Recupera um instante, recusando também datas ingênuas no banco."""
    momento = datetime.fromisoformat(valor)
    if momento.tzinfo is None or momento.utcoffset() is None:
        raise ValueError("Data armazenada deve conter timezone explícito.")
    return momento


def _data_opcional_do_texto(valor: str | None) -> datetime | None:
    """Desserializa uma data opcional."""
    return None if valor is None else _data_do_texto(valor)


def _momento_para_texto(valor: datetime | None) -> str:
    """Usa o relógio UTC somente quando nenhum instante foi informado."""
    return _data_para_texto(datetime.now(timezone.utc) if valor is None else valor)


def _json(valor: Any) -> str:
    """Serializa JSON determinístico e ESTRITO: inf/NaN são erro, não dado."""
    return json.dumps(valor, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _objeto_do_json(texto: str) -> dict[str, Any]:
    """Recupera um objeto JSON sem mascarar dados malformados."""
    valor = json.loads(texto)
    if not isinstance(valor, dict):
        raise ValueError("Esperado objeto JSON armazenado.")
    return valor


def _proveniencia_para_json(proveniencia: Proveniencia) -> str:
    """Serializa todos os campos e valida cada instante da proveniência."""
    return _json({
        "fonte": proveniencia.fonte,
        "coletado_em": _data_para_texto(proveniencia.coletado_em),
        "versao_adaptador": proveniencia.versao_adaptador,
        "id_externo": proveniencia.id_externo,
        "tribunal": proveniencia.tribunal,
        "grau": proveniencia.grau,
        "janela_consulta": proveniencia.janela_consulta,
        "cursor_paginacao": proveniencia.cursor_paginacao,
        "atualizacao_origem_em": _data_opcional_para_texto(proveniencia.atualizacao_origem_em),
        "filtros": proveniencia.filtros,
    })


def _proveniencia_do_json(texto: str) -> Proveniencia:
    """Reconstrói a proveniência completa, sem defaults que escondam perdas."""
    dados = _objeto_do_json(texto)
    return Proveniencia(
        fonte=dados["fonte"],
        coletado_em=_data_do_texto(dados["coletado_em"]),
        versao_adaptador=dados["versao_adaptador"],
        id_externo=dados["id_externo"],
        tribunal=dados["tribunal"],
        grau=dados["grau"],
        janela_consulta=dados["janela_consulta"],
        cursor_paginacao=dados["cursor_paginacao"],
        atualizacao_origem_em=_data_opcional_do_texto(dados["atualizacao_origem_em"]),
        filtros=dados["filtros"],
    )


def _instrucoes_sql(sql: str) -> Iterator[str]:
    """Separa SQL com o parser SQLite, respeitando strings, comentários e triggers."""
    fragmentos: list[str] = []
    for caractere in sql:
        fragmentos.append(caractere)
        if caractere == ";" and sqlite3.complete_statement("".join(fragmentos)):
            yield "".join(fragmentos)
            fragmentos.clear()
    restante = "".join(fragmentos)
    if restante.strip():
        yield restante


def _validar_limite(limite: int) -> None:
    """Impede que limite negativo desative silenciosamente o LIMIT do SQLite."""
    if limite < 0:
        raise ValueError("Limite não pode ser negativo.")


class Banco:
    """Conexão local e repositórios; escritas avulsas são autocommit."""

    def __init__(self, caminho: Path | str) -> None:
        self._conexao = sqlite3.connect(caminho, isolation_level=None, timeout=5.0)
        self._fechado = False
        self._conexao.row_factory = sqlite3.Row
        try:
            self._conexao.execute("PRAGMA busy_timeout=5000")
            self._conexao.execute("PRAGMA journal_mode=WAL")
            self._conexao.execute("PRAGMA foreign_keys=ON")
            self._aplicar_migracoes()
        except BaseException:
            self.fechar()
            raise
        self.observacoes = RepositorioObservacoes(self._conexao)
        self.processos = RepositorioProcessos(self._conexao)
        self.partes = RepositorioPartes(self._conexao)
        self.eventos = RepositorioEventos(self._conexao)
        self.entregas = RepositorioEntregas(self._conexao)
        self.chaves = RepositorioChaves(self._conexao)
        self.auditoria = RepositorioAuditoria(self._conexao)

    def _aplicar_migracoes(self) -> None:
        """Aplica cada versão atomicamente, consultando o registro sob trava de escrita."""
        self._conexao.execute("""
            CREATE TABLE IF NOT EXISTS _migracoes (
                versao INTEGER PRIMARY KEY,
                aplicada_em TEXT NOT NULL
            )
        """)
        for versao, sql in sorted(_MIGRACOES.items()):
            with self.transacao():
                aplicada = self._conexao.execute(
                    "SELECT 1 FROM _migracoes WHERE versao = ?", (versao,)
                ).fetchone()
                if aplicada is not None:
                    continue
                # executescript faria commit implícito e quebraria a atomicidade.
                for instrucao in _instrucoes_sql(sql):
                    self._conexao.execute(instrucao)
                self._conexao.execute(
                    "INSERT INTO _migracoes (versao, aplicada_em) VALUES (?, ?)",
                    (versao, _momento_para_texto(None)),
                )
            _LOG.debug("Migração SQLite aplicada: versão %s", versao)

    def __enter__(self) -> Banco:
        """Retorna o banco gerenciado."""
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Fecha o banco sem suprimir exceções."""
        self.fechar()

    def fechar(self) -> None:
        """Fecha a conexão uma única vez; transações abertas não são confirmadas."""
        if not self._fechado:
            self._conexao.close()
            self._fechado = True

    @contextmanager
    def transacao(self) -> Iterator[Banco]:
        """Reserva escrita e confirma tudo ou desfaz tudo, propagando a exceção."""
        self._conexao.execute("BEGIN IMMEDIATE")
        try:
            yield self
            self._conexao.commit()
        except BaseException:
            self._conexao.rollback()
            raise

    def exportar_backup(self, caminho_destino: Path | str) -> None:
        """Exporta snapshot pela API SQLite, sem sobrescrever nem confirmar transação."""
        destino = Path(caminho_destino)
        if destino.exists():
            raise FileExistsError(f"Destino de backup já existe: {destino}")
        if self._conexao.in_transaction:
            raise ValueError("Backup exige ausência de transação ativa.")
        descritor = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descritor)
        copia: sqlite3.Connection | None = None
        try:
            copia = sqlite3.connect(destino, isolation_level=None)
            self._conexao.backup(copia)
        except BaseException:
            if copia is not None:
                copia.close()
                copia = None
            destino.unlink()
            raise
        finally:
            if copia is not None:
                copia.close()


class _Repositorio:
    """Compartilha a conexão e a fronteira transacional do banco."""

    def __init__(self, conexao: sqlite3.Connection) -> None:
        self._conexao = conexao


class RepositorioObservacoes(_Repositorio):
    """Observações imutáveis e idempotentes por conteúdo e fonte."""

    def adicionar(self, obs: Observacao) -> None:
        """Insere sem duplicar a identidade de ingestão — e sem engolir erro.

        Duplicata legítima (mesma chave de idempotência) é no-op; qualquer
        outra violação de integridade (ex.: campo obrigatório ausente) precisa
        estourar, nunca fingir ingestão bem-sucedida.
        """
        try:
            self._conexao.execute(
                """INSERT INTO observacoes
                   (id, cnj, tipo, conteudo_json, proveniencia_json, hash_conteudo, fonte, criado_em)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    obs.id, obs.cnj, obs.tipo, _json(obs.conteudo),
                    _proveniencia_para_json(obs.proveniencia), obs.hash_conteudo,
                    obs.proveniencia.fonte, _data_para_texto(obs.criado_em),
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" not in str(exc):
                raise  # violação fora da chave de idempotência (ex.: NOT NULL)
            duplicada = self._conexao.execute(
                """SELECT 1 FROM observacoes
                   WHERE cnj = ? AND tipo = ? AND hash_conteudo = ? AND fonte = ?""",
                (obs.cnj, obs.tipo, obs.hash_conteudo, obs.proveniencia.fonte),
            ).fetchone()
            if duplicada is None:
                raise

    def por_cnj(self, cnj: str) -> list[Observacao]:
        """Lista observações do CNJ por instante de criação crescente."""
        linhas = self._conexao.execute(
            "SELECT * FROM observacoes WHERE cnj = ? ORDER BY criado_em, rowid", (cnj,)
        ).fetchall()
        return [Observacao(
            id=linha["id"], cnj=linha["cnj"], tipo=linha["tipo"],
            conteudo=_objeto_do_json(linha["conteudo_json"]),
            proveniencia=_proveniencia_do_json(linha["proveniencia_json"]),
            hash_conteudo=linha["hash_conteudo"], criado_em=_data_do_texto(linha["criado_em"]),
        ) for linha in linhas]

    def contar(self) -> int:
        """Conta observações efetivamente armazenadas."""
        return int(self._conexao.execute("SELECT COUNT(*) FROM observacoes").fetchone()[0])


class RepositorioProcessos(_Repositorio):
    """Instâncias conhecidas, sem inferir inexistência de processos."""

    def registrar_instancia(self, cnj: str, instancia: Instancia) -> None:
        """Registra identidade única; violação de integridade sempre estoura."""
        try:
            self._conexao.execute(
                """INSERT INTO instancias
                   (cnj, fonte, tribunal, grau, sistema, id_origem, primeiro_registro)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    cnj, instancia.fonte, instancia.tribunal, instancia.grau,
                    instancia.sistema, instancia.id_origem,
                    _data_opcional_para_texto(instancia.primeiro_registro),
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" not in str(exc):
                raise  # violação fora da identidade (ex.: NOT NULL)
            duplicada = self._conexao.execute(
                """SELECT 1 FROM instancias WHERE cnj = ? AND fonte = ? AND grau IS ?
                   AND tribunal IS ? AND sistema IS ? AND id_origem IS ?""",
                (cnj, instancia.fonte, instancia.grau, instancia.tribunal,
                 instancia.sistema, instancia.id_origem),
            ).fetchone()
            if duplicada is None:
                raise

    def instancias(self, cnj: str) -> list[Instancia]:
        """Recupera instâncias na ordem do primeiro armazenamento."""
        linhas = self._conexao.execute(
            "SELECT * FROM instancias WHERE cnj = ? ORDER BY id", (cnj,)
        ).fetchall()
        return [Instancia(
            fonte=linha["fonte"], tribunal=linha["tribunal"], grau=linha["grau"],
            sistema=linha["sistema"], id_origem=linha["id_origem"],
            primeiro_registro=_data_opcional_do_texto(linha["primeiro_registro"]),
        ) for linha in linhas]

    def cnjs_conhecidos(self) -> list[str]:
        """Une e ordena CNJs de instâncias e observações, eliminando duplicatas."""
        linhas = self._conexao.execute(
            "SELECT cnj FROM instancias UNION SELECT cnj FROM observacoes ORDER BY cnj"
        ).fetchall()
        return [linha["cnj"] for linha in linhas]

    def contar_cnjs(self) -> int:
        """Conta a mesma união usada na enumeração de CNJs conhecidos."""
        linha = self._conexao.execute(
            "SELECT COUNT(*) FROM (SELECT cnj FROM instancias UNION SELECT cnj FROM observacoes)"
        ).fetchone()
        return int(linha[0])


class RepositorioPartes(_Repositorio):
    """Partes vinculadas a CNJ com a proveniência original preservada."""

    def registrar(self, cnj: str, parte: Parte, proveniencia: Proveniencia) -> None:
        """Registra a identidade da parte; violação de integridade sempre estoura."""
        try:
            self._conexao.execute(
                """INSERT INTO partes
                   (cnj, nome, polo, documento, origem_documento, advogados_json, proveniencia_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    cnj, parte.nome, parte.polo, parte.documento, parte.origem_documento,
                    _json(parte.advogados), _proveniencia_para_json(proveniencia),
                ),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" not in str(exc):
                raise  # violação fora da identidade (ex.: NOT NULL)
            duplicada = self._conexao.execute(
                """SELECT 1 FROM partes WHERE cnj = ? AND nome = ? AND polo IS ?
                   AND documento IS ? AND origem_documento IS ?""",
                (cnj, parte.nome, parte.polo, parte.documento, parte.origem_documento),
            ).fetchone()
            if duplicada is None:
                raise

    def por_cnj(self, cnj: str) -> list[tuple[Parte, Proveniencia]]:
        """Recupera partes, advogados e proveniências na ordem de armazenamento."""
        linhas = self._conexao.execute(
            "SELECT * FROM partes WHERE cnj = ? ORDER BY id", (cnj,)
        ).fetchall()
        return [(Parte(
            nome=linha["nome"], polo=linha["polo"], documento=linha["documento"],
            origem_documento=linha["origem_documento"],
            advogados=tuple(json.loads(linha["advogados_json"])),
        ), _proveniencia_do_json(linha["proveniencia_json"])) for linha in linhas]


class RepositorioEventos(_Repositorio):
    """Outbox persistente; nenhum processamento ou envio ocorre aqui."""

    @staticmethod
    def _evento(linha: sqlite3.Row) -> Evento:
        """Reconstrói o modelo de um evento armazenado."""
        return Evento(
            id=linha["id"], tipo=linha["tipo"], cnj=linha["cnj"],
            payload=_objeto_do_json(linha["payload_json"]),
            criado_em=_data_do_texto(linha["criado_em"]),
        )

    def enfileirar(self, evento: Evento) -> None:
        """Armazena o evento pendente; colisões de id são erros de integridade."""
        self._conexao.execute(
            """INSERT INTO eventos_outbox (id, tipo, cnj, payload_json, criado_em)
               VALUES (?, ?, ?, ?, ?)""",
            (evento.id, evento.tipo, evento.cnj, _json(evento.payload), _data_para_texto(evento.criado_em)),
        )

    def pendentes(self, limite: int = 50, max_tentativas: int | None = None) -> list[Evento]:
        """Lista eventos não entregues; o teto é aplicado ANTES do limite.

        Sem ``max_tentativas``, lista todos os pendentes (visão de diagnóstico);
        com ele, exclui os retidos para não deixá-los travarem a fila.
        """
        _validar_limite(limite)
        if max_tentativas is not None and (type(max_tentativas) is not int or max_tentativas < 0):
            raise ValueError("max_tentativas deve ser inteiro não negativo ou None.")
        consulta = "SELECT * FROM eventos_outbox WHERE entregue_em IS NULL"
        parametros: list[object] = []
        if max_tentativas is not None:
            consulta += " AND entregas_tentativas < ?"
            parametros.append(max_tentativas)
        consulta += " ORDER BY criado_em, rowid LIMIT ?"
        parametros.append(limite)
        linhas = self._conexao.execute(consulta, tuple(parametros)).fetchall()
        return [self._evento(linha) for linha in linhas]

    def contar_retidos(self, max_tentativas: int) -> int:
        """Conta eventos ainda pendentes que atingiram o teto de tentativas."""
        if type(max_tentativas) is not int or max_tentativas < 0:
            raise ValueError("max_tentativas deve ser inteiro não negativo.")
        linha = self._conexao.execute(
            """SELECT COUNT(*) FROM eventos_outbox
               WHERE entregue_em IS NULL AND entregas_tentativas >= ?""",
            (max_tentativas,),
        ).fetchone()
        return int(linha[0])

    def marcar_entregue(self, id: str, em: datetime) -> None:
        """Marca a entrega sem apagar o evento; id inexistente gera KeyError."""
        cursor = self._conexao.execute(
            "UPDATE eventos_outbox SET entregue_em = ? WHERE id = ?", (_data_para_texto(em), id)
        )
        if cursor.rowcount == 0:
            raise KeyError(id)

    def registrar_falha(self, id: str, motivo: str, em: datetime) -> None:
        """Incrementa falhas e preserva o evento pendente, o erro e seu instante."""
        cursor = self._conexao.execute(
            """UPDATE eventos_outbox SET entregas_tentativas = entregas_tentativas + 1,
               ultimo_erro = ?, ultima_tentativa_em = ? WHERE id = ?""",
            (motivo, _data_para_texto(em), id),
        )
        if cursor.rowcount == 0:
            raise KeyError(id)

    def obter(self, id: str) -> Evento | None:
        """Retorna o evento, ou None exclusivamente quando o id não existe."""
        linha = self._conexao.execute("SELECT * FROM eventos_outbox WHERE id = ?", (id,)).fetchone()
        return None if linha is None else self._evento(linha)


class RepositorioEntregas(_Repositorio):
    """Histórico imutável de tentativas de webhook, sem acesso à rede."""

    def registrar(
        self,
        evento_id: str,
        destino_url: str,
        status_http: int | None,
        sucesso: bool,
        tentativa: int,
        detalhe: str | None,
        em: datetime | None = None,
    ) -> None:
        """Armazena uma tentativa, exigindo que o evento exista."""
        self._conexao.execute(
            """INSERT INTO entregas_webhook
               (evento_id, destino_url, status_http, sucesso, tentativa, detalhe, em)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (evento_id, destino_url, status_http, sucesso, tentativa, detalhe, _momento_para_texto(em)),
        )

    def historico(self, evento_id: str) -> list[dict[str, Any]]:
        """Lista tentativas por instante e número, com bool e datetime restaurados."""
        linhas = self._conexao.execute(
            """SELECT * FROM entregas_webhook WHERE evento_id = ?
               ORDER BY em, tentativa, id""", (evento_id,)
        ).fetchall()
        return [{
            "id": linha["id"], "evento_id": linha["evento_id"],
            "destino_url": linha["destino_url"], "status_http": linha["status_http"],
            "sucesso": bool(linha["sucesso"]), "tentativa": linha["tentativa"],
            "detalhe": linha["detalhe"], "em": _data_do_texto(linha["em"]),
        } for linha in linhas]


class RepositorioChaves(_Repositorio):
    """Metadados de chaves; a chave plana jamais é persistida ou registrada em log."""

    @staticmethod
    def _info(linha: sqlite3.Row) -> ChaveApiInfo:
        """Reconstrói metadados, incluindo revogação opcional."""
        return ChaveApiInfo(
            id=linha["id"], nome=linha["nome"], prefixo=linha["prefixo"],
            hash_sha256=linha["hash_sha256"], criada_em=_data_do_texto(linha["criada_em"]),
            revogada_em=_data_opcional_do_texto(linha["revogada_em"]),
        )

    def criar(self, chave_plana: str, nome: str, criada_em: datetime | None = None) -> ChaveApiInfo:
        """Cria chave válida, persistindo apenas hash e prefixo público de oito caracteres."""
        if len(chave_plana) < 16 or any(caractere.isspace() for caractere in chave_plana):
            raise ValueError("Chave deve ter ao menos 16 caracteres e não pode conter espaços.")
        momento = _momento_para_texto(criada_em)
        info = ChaveApiInfo(
            id=uuid4().hex, nome=nome, prefixo=chave_plana[:8],
            hash_sha256=hash_chave(chave_plana), criada_em=_data_do_texto(momento),
        )
        self._conexao.execute(
            """INSERT INTO chaves_api (id, nome, prefixo, hash_sha256, criada_em, revogada_em)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (info.id, info.nome, info.prefixo, info.hash_sha256, momento, None),
        )
        return info

    def validar(self, chave_plana: str) -> ChaveApiInfo | None:
        """Compara hashes em tempo constante; chave revogada não autentica."""
        linhas = self._conexao.execute("SELECT * FROM chaves_api ORDER BY criada_em, rowid").fetchall()
        for linha in linhas:
            if verificar_hash(chave_plana, linha["hash_sha256"]):
                info = self._info(linha)
                return info if info.ativa else None
        return None

    def revogar(self, id: str) -> bool:
        """Revoga uma única vez; id ausente ou já revogado retorna False."""
        cursor = self._conexao.execute(
            "UPDATE chaves_api SET revogada_em = ? WHERE id = ? AND revogada_em IS NULL",
            (_momento_para_texto(None), id),
        )
        return cursor.rowcount == 1

    def listar(self) -> list[ChaveApiInfo]:
        """Lista metadados de chaves ativas e revogadas, nunca seu texto plano."""
        linhas = self._conexao.execute("SELECT * FROM chaves_api ORDER BY criada_em, rowid").fetchall()
        return [self._info(linha) for linha in linhas]


class RepositorioAuditoria(_Repositorio):
    """Trilha local de ações, com datas e detalhes preservados."""

    def registrar(
        self,
        acao: str,
        ator: str,
        detalhes: dict[str, Any] | None = None,
        em: datetime | None = None,
    ) -> None:
        """Acrescenta um registro sem sobrescrever ações anteriores."""
        self._conexao.execute(
            "INSERT INTO auditoria (id, acao, ator, detalhes_json, em) VALUES (?, ?, ?, ?, ?)",
            (uuid4().hex, acao, ator, _json({} if detalhes is None else detalhes), _momento_para_texto(em)),
        )

    def recentes(self, limite: int = 50) -> list[RegistroAuditoria]:
        """Lista registros do mais recente ao mais antigo."""
        _validar_limite(limite)
        linhas = self._conexao.execute(
            "SELECT * FROM auditoria ORDER BY em DESC, rowid DESC LIMIT ?", (limite,)
        ).fetchall()
        return [RegistroAuditoria(
            id=linha["id"], acao=linha["acao"], ator=linha["ator"],
            detalhes=_objeto_do_json(linha["detalhes_json"]), em=_data_do_texto(linha["em"]),
        ) for linha in linhas]
