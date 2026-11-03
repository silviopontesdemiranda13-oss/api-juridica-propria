"""Cliente WSGI em memória para testes HTTP totalmente offline."""
from __future__ import annotations

import json
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING, Any
from wsgiref.util import setup_testing_defaults

if TYPE_CHECKING:
    from api_juridica.api.app import Aplicacao


@dataclass
class RespostaTeste:
    """Resposta HTTP capturada sem abrir conexões de rede."""

    status: int
    cabecalhos: dict[str, str]
    corpo: bytes

    def json(self) -> Any:
        """Decodifica o corpo JSON usando UTF-8."""
        return json.loads(self.corpo.decode("utf-8"))


class ClienteTeste:
    """Executa uma aplicação WSGI diretamente, com ambiente sintético."""

    def __init__(self, app: Aplicacao) -> None:
        """Mantém a aplicação sob teste, sem iniciar servidor."""
        self.app = app

    def requisicao(
        self,
        metodo: str,
        caminho: str,
        corpo_json: Any | None = None,
        chave: str | None = "ak_teste123456789",
        content_type: str | None = "application/json",
        cabecalhos_extras: dict[str, Any] | None = None,
    ) -> RespostaTeste:
        """Monta o ambiente WSGI e recolhe status, cabeçalhos e bytes."""
        corpo = b"" if corpo_json is None else json.dumps(
            corpo_json, ensure_ascii=False
        ).encode("utf-8")
        environ: dict[str, Any] = {}
        setup_testing_defaults(environ)
        environ.update({
            "REQUEST_METHOD": metodo,
            "SCRIPT_NAME": "",
            "PATH_INFO": caminho,
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(corpo)),
            "wsgi.input": BytesIO(corpo),
        })
        if content_type is not None:
            environ["CONTENT_TYPE"] = content_type
        if chave is not None:
            environ["HTTP_AUTHORIZATION"] = f"Bearer {chave}"
        environ.update(cabecalhos_extras or {})
        status_capturado: list[str] = []
        cabecalhos_capturados: dict[str, str] = {}

        def start_response(
            status: str, cabecalhos: list[tuple[str, str]], exc_info: Any = None
        ) -> None:
            """Captura os metadados produzidos pela aplicação."""
            status_capturado.append(status)
            cabecalhos_capturados.update(cabecalhos)

        resultado = self.app(environ, start_response)
        try:
            corpo_resposta = b"".join(resultado)
        finally:
            fechar = getattr(resultado, "close", None)
            if fechar is not None:
                fechar()
        return RespostaTeste(
            status=int(status_capturado[-1].split(" ", 1)[0]),
            cabecalhos=cabecalhos_capturados,
            corpo=corpo_resposta,
        )
