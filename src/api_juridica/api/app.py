"""Fachada HTTP WSGI com dependências de domínio injetáveis."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from http import HTTPStatus
from typing import Any, Callable, Iterable, Literal, NoReturn, Protocol
from uuid import uuid4

from ..cnj import CnjInvalido, validar
from ..modelos import (
    ChaveApiInfo,
    Instancia,
    Observacao,
    PedidoConsulta,
    RelatorioConferencia,
    VisaoJob,
    agora_utc,
    para_dict,
)
from .auth import extrair_chave
from .erros import (
    ErroApi,
    cnj_invalido,
    corpo_invalido,
    erro_interno,
    exportacao_vazia,
    job_nao_encontrado,
    metodo_nao_permitido,
    nao_armazenado,
    nao_autenticado,
    recurso_desconhecido,
)


class ObservacoesLeitura(Protocol):
    """Acesso somente de leitura às observações de um processo."""

    def por_cnj(self, cnj: str) -> list[Observacao]:
        """Busca as observações associadas ao CNJ normalizado."""
        ...


class ProcessosLeitura(Protocol):
    """Acesso somente de leitura às instâncias de um processo."""

    def instancias(self, cnj: str) -> list[Instancia]:
        """Busca as instâncias conhecidas do CNJ normalizado."""
        ...


class RepositorioLeitura(Protocol):
    """Agrupa os serviços de leitura usados pela API."""

    observacoes: ObservacoesLeitura
    processos: ProcessosLeitura


class FilaConsultas(Protocol):
    """Contrato de submissão e acompanhamento de consultas assíncronas."""

    def submeter(self, pedido: PedidoConsulta) -> str:
        """Aceita um pedido e devolve o identificador do job."""
        ...

    def obter(self, id: str) -> VisaoJob | None:
        """Retorna a visão do job, quando conhecido."""
        ...


class ConferidorAstrea(Protocol):
    """Contrato de conferência de uma exportação local do Astrea."""

    def conferir_arquivo(self, caminho: str, aba: str | None) -> RelatorioConferencia:
        """Confere o arquivo e a aba informados, sem decisão cadastral implícita."""
        ...


class ValidadorChaves(Protocol):
    """Valida credenciais sem expor a implementação de armazenamento."""

    def validar(self, chave_plana: str) -> ChaveApiInfo | None:
        """Devolve os metadados de uma chave válida, ou None."""
        ...


class RegistradorAuditoria(Protocol):
    """Registra ações identificadas pelo nome da chave autenticada."""

    def registrar(
        self,
        acao: str,
        ator: str,
        detalhes: dict[str, Any] | None = None,
        em: datetime | None = None,
    ) -> None:
        """Persiste uma ação e seus detalhes no instante informado."""
        ...


Resposta = tuple[int, dict[str, Any]]
Tratador = Callable[[dict[str, Any], dict[str, str], ChaveApiInfo | None], Resposta]
logger = logging.getLogger(__name__)


class Aplicacao:
    """Aplicação WSGI pura, sem servidor ou acesso externo próprios."""

    def __init__(
        self,
        repositorio: RepositorioLeitura,
        fila: FilaConsultas,
        conferidor: ConferidorAstrea,
        chaves: ValidadorChaves,
        auditoria: RegistradorAuditoria | None = None,
        limite_corpo_bytes: int = 1_048_576,
    ) -> None:
        """Injeta os serviços utilizados pelos tratadores HTTP."""
        self.repositorio = repositorio
        self.fila = fila
        self.conferidor = conferidor
        self.chaves = chaves
        self.auditoria = auditoria
        self.limite_corpo_bytes = limite_corpo_bytes
        rotas: list[tuple[str, str, Tratador]] = [
            ("GET", "/saude", self._saude),
            ("POST", "/v1/consultas", self._consultar),
            ("GET", "/v1/consultas/{id}", self._obter_job),
            ("GET", "/v1/processos/{cnj}", self._obter_processo),
            ("POST", "/v1/processos/{cnj}/atualizacoes", self._atualizar),
            ("POST", "/v1/conferencias/astrea", self._conferir_astrea),
        ]
        self._rotas = [
            (metodo, re.compile(re.sub(
                r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(padrao)
            )), tratador)
            for metodo, padrao, tratador in rotas
        ]

    def __call__(
        self, environ: dict[str, Any], start_response: Callable[..., Any]
    ) -> Iterable[bytes]:
        """Processa uma requisição e devolve um iterável de bytes JSON."""
        request_id = uuid4().hex
        cabecalhos_extras: list[tuple[str, str]] = []
        try:
            try:
                chave = None
                if environ.get("PATH_INFO") != "/saude":
                    token = extrair_chave(
                        environ.get("HTTP_AUTHORIZATION"), environ.get("HTTP_X_API_KEY")
                    )
                    chave = self.chaves.validar(token) if token is not None else None
                    if chave is None:
                        raise nao_autenticado()
                status, dados = self._despachar(environ, chave)
            except ErroApi as erro:
                status, dados = erro.status_http, erro.para_resposta()
                if status == 405:
                    cabecalhos_extras.append(("Allow", ", ".join(erro.detalhes["permitidos"])))
            corpo = json.dumps(dados, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except Exception:
            logger.exception("Falha inesperada na requisição %s", request_id)
            erro = erro_interno()
            status = erro.status_http
            cabecalhos_extras = []
            corpo = json.dumps(erro.para_resposta(), ensure_ascii=False).encode("utf-8")
        cabecalhos = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(corpo))),
            ("X-Request-Id", request_id),
        ]
        if status == 401:
            cabecalhos.append(("WWW-Authenticate", "Bearer"))
        cabecalhos.extend(cabecalhos_extras)
        start_response(f"{status} {HTTPStatus(status).phrase}", cabecalhos)
        return [corpo]

    def _despachar(self, environ: dict[str, Any], chave: ChaveApiInfo | None) -> Resposta:
        """Seleciona um único tratador a partir da tabela declarativa."""
        caminho = environ.get("PATH_INFO", "")
        metodo = environ.get("REQUEST_METHOD", "GET")
        permitidos: list[str] = []
        for permitido, padrao, tratador in self._rotas:
            parametros = padrao.fullmatch(caminho)
            if parametros is not None:
                if permitido not in permitidos:
                    permitidos.append(permitido)
                if metodo == permitido:
                    return tratador(environ, parametros.groupdict(), chave)
        if permitidos:
            raise metodo_nao_permitido(metodo, permitidos)
        raise recurso_desconhecido(caminho)

    def _saude(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Informa que a fachada está disponível sem acessar dependências."""
        return 200, {"status": "ok"}

    def _consultar(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Submete uma consulta CNJ com a identidade autenticada."""
        dados = self._ler_objeto(environ)
        if "cnj" not in dados:
            raise corpo_invalido("campo cnj obrigatório")
        cnj = self._normalizar_cnj(dados["cnj"])
        return self._submeter(cnj, "consulta_cnj", chave, environ["PATH_INFO"])

    def _submeter(
        self, cnj: str, tipo: Literal["consulta_cnj", "atualizacao_cnj"],
        chave: ChaveApiInfo | None, rota: str,
    ) -> Resposta:
        """Cria o pedido comum às consultas iniciais e às atualizações."""
        assert chave is not None
        pedido = PedidoConsulta(tipo, cnj, chave.nome, agora_utc())
        id_job = self.fila.submeter(pedido)
        self._auditar(rota, chave, {"cnj": cnj, "id": id_job})
        return 202, {
            "id": id_job, "tipo": pedido.tipo, "estado": "pendente", "cnj": cnj
        }

    def _obter_job(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Obtém um job incluindo a cobertura calculada por fonte."""
        job = self.fila.obter(parametros["id"])
        if job is None:
            raise job_nao_encontrado(parametros["id"])
        return 200, {**para_dict(job), "cobertura_resumida": job.cobertura_resumida.value}

    def _obter_processo(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Devolve somente os dados armazenados, sem inferir inexistência."""
        cnj = self._normalizar_cnj(parametros["cnj"])
        observacoes = self.repositorio.observacoes.por_cnj(cnj)
        instancias = self.repositorio.processos.instancias(cnj)
        if not observacoes and not instancias:
            raise nao_armazenado(cnj)
        return 200, {
            "cnj": cnj,
            "instancias": para_dict(instancias),
            "observacoes": para_dict(observacoes),
            "total_observacoes": len(observacoes),
        }

    def _atualizar(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Valida o objeto JSON e agenda a atualização do CNJ da rota."""
        self._ler_objeto(environ)
        cnj = self._normalizar_cnj(parametros["cnj"])
        return self._submeter(cnj, "atualizacao_cnj", chave, environ["PATH_INFO"])

    def _conferir_astrea(
        self, environ: dict[str, Any], parametros: dict[str, str], chave: ChaveApiInfo | None
    ) -> Resposta:
        """Confere a exportação declarada e traduz falhas previstas do arquivo."""
        dados = self._ler_objeto(environ)
        caminho = dados.get("caminho_arquivo")
        aba = dados.get("aba")
        if not isinstance(caminho, str) or not caminho.strip():
            raise corpo_invalido("caminho_arquivo deve ser texto não vazio")
        if aba is not None and not isinstance(aba, str):
            raise corpo_invalido("aba deve ser texto ou null")
        try:
            relatorio = self.conferidor.conferir_arquivo(caminho, aba)
        except FileNotFoundError:
            raise recurso_desconhecido(caminho) from None
        except ValueError as falha:
            erro = exportacao_vazia()
            erro.detalhes["detalhe"] = str(falha)
            raise erro from None
        self._auditar(environ["PATH_INFO"], chave, {"caminho_arquivo": caminho, "aba": aba})
        return 200, para_dict(relatorio)

    def _auditar(
        self, rota: str, chave: ChaveApiInfo | None, detalhes: dict[str, Any]
    ) -> None:
        """Registra a mutação sem tornar a disponibilidade da auditoria obrigatória."""
        if self.auditoria is None:
            return
        assert chave is not None
        try:
            self.auditoria.registrar(
                acao=rota, ator=chave.nome, detalhes=detalhes, em=agora_utc()
            )
        except Exception:
            logger.exception("Falha ao registrar auditoria da rota %s", rota)

    def _ler_objeto(self, environ: dict[str, Any]) -> dict[str, Any]:
        """Lê apenas o comprimento declarado e exige um objeto JSON UTF-8."""
        tipo = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
        if tipo != "application/json":
            raise corpo_invalido("Content-Type deve ser application/json")
        comprimento = environ.get("CONTENT_LENGTH", "")
        if not isinstance(comprimento, str) or re.fullmatch(r"[0-9]+", comprimento) is None:
            raise corpo_invalido("CONTENT_LENGTH inválido")
        try:
            tamanho = int(comprimento)
        except ValueError:
            raise corpo_invalido("CONTENT_LENGTH inválido") from None
        if tamanho > self.limite_corpo_bytes:
            raise corpo_invalido("corpo excede limite")
        fluxo = environ.get("wsgi.input")
        if fluxo is None:
            raise corpo_invalido("fluxo de entrada ausente")
        corpo = fluxo.read(tamanho)
        if len(corpo) != tamanho:
            raise corpo_invalido("corpo incompleto")
        try:
            dados = json.loads(corpo.decode("utf-8"), parse_constant=self._rejeitar_constante)
        except (ValueError, UnicodeError):
            raise corpo_invalido("JSON inválido") from None
        if not isinstance(dados, dict):
            raise corpo_invalido("esperado objeto JSON")
        return dados

    @staticmethod
    def _rejeitar_constante(valor: str) -> NoReturn:
        """Recusa NaN e infinitos, que não pertencem ao padrão JSON."""
        raise ValueError(f"Constante JSON inválida: {valor}")

    @staticmethod
    def _normalizar_cnj(valor: str) -> str:
        """Traduz falhas de validação do domínio para o erro público 422."""
        try:
            return validar(valor).normalizado
        except CnjInvalido as erro:
            raise cnj_invalido(erro.motivo) from None
