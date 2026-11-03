"""Erros tipados e respostas estáveis da API jurídica."""
from __future__ import annotations

from typing import Any


class ErroApi(Exception):
    """Erro público com código, status HTTP, mensagem e detalhes."""

    def __init__(
        self, codigo: str, status_http: int, mensagem: str,
        detalhes: dict[str, Any] | None = None,
    ) -> None:
        """Inicializa os campos públicos sem compartilhar detalhes padrão."""
        super().__init__(mensagem)
        self.codigo: str = codigo
        self.status_http: int = status_http
        self.mensagem: str = mensagem
        self.detalhes: dict[str, Any] = {} if detalhes is None else dict(detalhes)

    def para_resposta(self) -> dict[str, Any]:
        """Produz o envelope JSON público, sem expor o status no corpo."""
        return {"erro": {
            "codigo": self.codigo,
            "mensagem": self.mensagem,
            "detalhes": dict(self.detalhes),
        }}


def cnj_invalido(motivo: str) -> ErroApi:
    """Cria erro de validação do CNJ com o motivo informado."""
    return ErroApi("cnj_invalido", 422, f"CNJ inválido: {motivo}.", {"motivo": motivo})


def corpo_invalido(detalhe: str) -> ErroApi:
    """Cria erro de corpo de requisição inválido."""
    return ErroApi("corpo_invalido", 400, f"Corpo inválido: {detalhe}.", {"detalhe": detalhe})


def nao_autenticado() -> ErroApi:
    """Cria erro de credenciais ausentes ou inválidas."""
    return ErroApi(
        "nao_autenticado", 401,
        "Autenticação necessária: forneça uma chave de API válida.",
    )


def job_nao_encontrado(id: str) -> ErroApi:
    """Cria erro de job desconhecido preservando seu identificador."""
    return ErroApi("job_nao_encontrado", 404, f"Job não encontrado: {id}.", {"id": id})


def nao_armazenado(cnj: str) -> ErroApi:
    """Distingue ausência na base local de inexistência no tribunal."""
    return ErroApi(
        "nao_armazenado", 404,
        "Processo não armazenado na base local; essa ausência não comprova "
        "inexistência do processo nem ausência no tribunal.",
        {"cnj": cnj},
    )


def recurso_desconhecido(caminho: str) -> ErroApi:
    """Cria erro de rota desconhecida."""
    return ErroApi(
        "recurso_desconhecido", 404, f"Recurso desconhecido: {caminho}.", {"caminho": caminho}
    )


def metodo_nao_permitido(metodo: str, permitidos: list[str]) -> ErroApi:
    """Cria erro de método com cópia da lista de métodos permitidos."""
    return ErroApi(
        "metodo_nao_permitido", 405, f"Método não permitido: {metodo}.",
        {"permitidos": list(permitidos)},
    )


def exportacao_vazia() -> ErroApi:
    """Cria erro de exportação sem dados armazenados."""
    return ErroApi("exportacao_vazia", 422, "Não há dados armazenados para exportação.")


def fila_indisponivel(motivo: str) -> ErroApi:
    """Cria erro temporário da fila com seu motivo."""
    return ErroApi("fila_indisponivel", 503, f"Fila indisponível: {motivo}.", {"motivo": motivo})


def nao_implementado(recurso: str) -> ErroApi:
    """Cria erro de recurso ainda não implementado."""
    return ErroApi(
        "nao_implementado", 501, f"Recurso não implementado: {recurso}.", {"recurso": recurso}
    )


def erro_interno() -> ErroApi:
    """Cria resposta genérica de falha interna, sem dados sensíveis."""
    return ErroApi("erro_interno", 500, "Erro interno do servidor.")
