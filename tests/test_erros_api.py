"""Testes do contrato público dos erros tipados da API."""
from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any
from unittest import TestCase

from uteis import cnj_sintetico

if TYPE_CHECKING:
    from api_juridica.api.erros import ErroApi


class TestErrosApi(TestCase):
    """Confere códigos HTTP, mensagens estáveis e detalhes serializáveis."""

    def setUp(self) -> None:
        """Carrega o módulo sob teste sem alterar estado externo."""
        self.erros = import_module("api_juridica.api.erros")

    def _conferir(
        self, erro: ErroApi, codigo: str, status: int,
        mensagem: str, detalhes: dict[str, Any],
    ) -> None:
        """Compara todos os campos públicos e a resposta serializável."""
        self.assertIsInstance(erro, self.erros.ErroApi)
        self.assertIsInstance(erro, Exception)
        self.assertEqual(erro.codigo, codigo)
        self.assertEqual(erro.status_http, status)
        self.assertEqual(erro.mensagem, mensagem)
        self.assertEqual(str(erro), mensagem)
        self.assertEqual(erro.detalhes, detalhes)
        self.assertEqual(erro.para_resposta(), {
            "erro": {"codigo": codigo, "mensagem": mensagem, "detalhes": detalhes}
        })

    def test_erro_api_preserva_dados_informados(self) -> None:
        """A exceção preserva código, status, mensagem e detalhes."""
        erro = self.erros.ErroApi("exemplo", 409, "Conflito de exemplo.", {"campo": "id"})
        self._conferir(erro, "exemplo", 409, "Conflito de exemplo.", {"campo": "id"})

    def test_detalhes_default_sao_dicionario_vazio(self) -> None:
        """Omitir detalhes ou passar None sempre resulta em dicionário."""
        for erro in (
            self.erros.ErroApi("exemplo", 400, "Exemplo."),
            self.erros.ErroApi("exemplo", 400, "Exemplo.", None),
        ):
            with self.subTest(erro=erro):
                self._conferir(erro, "exemplo", 400, "Exemplo.", {})

    def test_detalhes_default_nao_sao_compartilhados(self) -> None:
        """Cada erro recebe seu próprio dicionário padrão."""
        primeiro = self.erros.ErroApi("exemplo", 400, "Exemplo.")
        segundo = self.erros.ErroApi("exemplo", 400, "Exemplo.")
        primeiro.detalhes["campo"] = "id"
        self.assertEqual(segundo.para_resposta()["erro"]["detalhes"], {})

    def test_erro_copia_detalhes_do_chamador(self) -> None:
        """Alterações posteriores no dicionário original não alteram o erro."""
        detalhes = {"campo": "id"}
        erro = self.erros.ErroApi("exemplo", 400, "Exemplo.", detalhes)
        detalhes["campo"] = "cnj"
        self.assertEqual(erro.detalhes, {"campo": "id"})

    def test_cnj_invalido(self) -> None:
        """O erro de CNJ inclui o motivo na mensagem e nos detalhes."""
        motivo = "dígito verificador divergente"
        self._conferir(
            self.erros.cnj_invalido(motivo), "cnj_invalido", 422,
            f"CNJ inválido: {motivo}.", {"motivo": motivo},
        )

    def test_corpo_invalido(self) -> None:
        """Corpo inválido é um erro de requisição com detalhe explícito."""
        detalhe = "JSON inválido"
        self._conferir(
            self.erros.corpo_invalido(detalhe), "corpo_invalido", 400,
            f"Corpo inválido: {detalhe}.", {"detalhe": detalhe},
        )

    def test_nao_autenticado(self) -> None:
        """Falta de autenticação não expõe dados de credenciais."""
        self._conferir(
            self.erros.nao_autenticado(), "nao_autenticado", 401,
            "Autenticação necessária: forneça uma chave de API válida.", {},
        )

    def test_job_nao_encontrado(self) -> None:
        """O identificador desconhecido acompanha o erro de job."""
        self._conferir(
            self.erros.job_nao_encontrado("job-ficticio"), "job_nao_encontrado", 404,
            "Job não encontrado: job-ficticio.", {"id": "job-ficticio"},
        )

    def test_nao_armazenado(self) -> None:
        """Ausência local possui um código próprio e o CNJ consultado."""
        cnj = cnj_sintetico()
        self._conferir(
            self.erros.nao_armazenado(cnj), "nao_armazenado", 404,
            "Processo não armazenado na base local; essa ausência não comprova "
            "inexistência do processo nem ausência no tribunal.", {"cnj": cnj},
        )

    def test_nao_armazenado_nao_afirma_inexistencia_no_tribunal(self) -> None:
        """A mensagem distingue falta de armazenamento de inexistência."""
        mensagem = self.erros.nao_armazenado(cnj_sintetico()).mensagem
        self.assertIn("base local", mensagem)
        self.assertIn("não comprova inexistência", mensagem)
        self.assertIn("nem ausência no tribunal", mensagem)

    def test_recurso_desconhecido(self) -> None:
        """Rotas desconhecidas preservam o caminho nos detalhes."""
        self._conferir(
            self.erros.recurso_desconhecido("/desconhecido"), "recurso_desconhecido", 404,
            "Recurso desconhecido: /desconhecido.", {"caminho": "/desconhecido"},
        )

    def test_metodo_nao_permitido(self) -> None:
        """O erro 405 fornece a lista exata de métodos permitidos."""
        self._conferir(
            self.erros.metodo_nao_permitido("POST", ["GET", "HEAD"]),
            "metodo_nao_permitido", 405, "Método não permitido: POST.",
            {"permitidos": ["GET", "HEAD"]},
        )

    def test_metodo_nao_permitido_copia_lista(self) -> None:
        """A lista de métodos não fica vinculada à lista do chamador."""
        permitidos = ["GET"]
        erro = self.erros.metodo_nao_permitido("POST", permitidos)
        permitidos.append("POST")
        self.assertEqual(erro.para_resposta()["erro"]["detalhes"], {"permitidos": ["GET"]})

    def test_exportacao_vazia(self) -> None:
        """Exportação sem dados resulta em 422."""
        self._conferir(
            self.erros.exportacao_vazia(), "exportacao_vazia", 422,
            "Não há dados armazenados para exportação.", {},
        )

    def test_fila_indisponivel(self) -> None:
        """Indisponibilidade da fila inclui seu motivo e status 503."""
        self._conferir(
            self.erros.fila_indisponivel("capacidade atingida"), "fila_indisponivel", 503,
            "Fila indisponível: capacidade atingida.", {"motivo": "capacidade atingida"},
        )

    def test_nao_implementado(self) -> None:
        """Recursos ainda indisponíveis retornam 501."""
        self._conferir(
            self.erros.nao_implementado("consulta em lote"), "nao_implementado", 501,
            "Recurso não implementado: consulta em lote.", {"recurso": "consulta em lote"},
        )

    def test_erro_interno(self) -> None:
        """A falha interna é genérica e não inclui informações sensíveis."""
        self._conferir(
            self.erros.erro_interno(), "erro_interno", 500, "Erro interno do servidor.", {},
        )
