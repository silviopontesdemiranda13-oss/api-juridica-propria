"""Testes puros da extração de chaves em cabeçalhos HTTP."""
from __future__ import annotations

import secrets
from importlib import import_module
from unittest import TestCase


def _token(comprimento: int = 32) -> str:
    """Gera um token sintético sem persistir segredos literais."""
    return secrets.token_hex((comprimento + 1) // 2)[:comprimento]


class TestAuth(TestCase):
    """Valida sintaxe, limites e rejeição de credenciais ambíguas."""

    def setUp(self) -> None:
        """Gera uma chave efêmera para cada teste."""
        self.auth = import_module("api_juridica.api.auth")
        self.chave = _token()

    def test_bearer_valido(self) -> None:
        """Authorization aceita Bearer com um token válido."""
        self.assertEqual(self.auth.extrair_chave(f"Bearer {self.chave}", None), self.chave)

    def test_bearer_case_insensitive(self) -> None:
        """A caixa do esquema não altera a chave."""
        for esquema in ("bearer", "BEARER", "bEaReR"):
            with self.subTest(esquema=esquema):
                self.assertEqual(
                    self.auth.extrair_chave(f"{esquema} {self.chave}", None), self.chave
                )

    def test_bearer_aceita_espacos_separadores_http(self) -> None:
        """Mais de um espaço ASCII ainda separa exatamente um token."""
        self.assertEqual(self.auth.extrair_chave(f"Bearer   {self.chave}", None), self.chave)

    def test_x_api_key_valido(self) -> None:
        """X-API-Key aceita um único token válido."""
        self.assertEqual(self.auth.extrair_chave(None, self.chave), self.chave)

    def test_ambos_iguais(self) -> None:
        """Dois cabeçalhos válidos e idênticos não são ambíguos."""
        self.assertEqual(
            self.auth.extrair_chave(f"Bearer {self.chave}", self.chave), self.chave
        )

    def test_ambos_diferentes_falham_fechados(self) -> None:
        """Duas chaves distintas não podem ganhar precedência silenciosa."""
        outra = self.chave + "x"
        self.assertIsNone(self.auth.extrair_chave(f"Bearer {self.chave}", outra))

    def test_authorization_invalido_nao_permite_fallback(self) -> None:
        """Um Authorization fornecido e inválido invalida ambos."""
        for authorization in ("", self.chave, f"Basic {self.chave}", f"Bearer {_token(7)}"):
            with self.subTest(authorization=authorization):
                self.assertIsNone(self.auth.extrair_chave(authorization, self.chave))

    def test_x_api_key_invalido_nao_permite_fallback(self) -> None:
        """Um X-API-Key fornecido e inválido invalida ambos."""
        for valor in ("", _token(7), self.chave + " " + _token()):
            with self.subTest(valor=valor):
                self.assertIsNone(self.auth.extrair_chave(f"Bearer {self.chave}", valor))

    def test_tokens_com_espaco_interno_sao_rejeitados(self) -> None:
        """Espaços e outros caracteres de separação não pertencem ao token."""
        for separador in (" ", "\t", "\n", "\r", "\v", "\f", "\u00a0"):
            token = self.chave + separador + _token()
            with self.subTest(separador=repr(separador)):
                self.assertIsNone(self.auth.extrair_chave(f"Bearer {token}", None))
                self.assertIsNone(self.auth.extrair_chave(None, token))

    def test_tokens_com_espaco_externo_sao_rejeitados(self) -> None:
        """Valores inválidos não são corrigidos com strip."""
        for token in (" " + self.chave, self.chave + " ", self.chave + "\n"):
            with self.subTest(token=token):
                self.assertIsNone(self.auth.extrair_chave(None, token))
        for authorization in (f" Bearer {self.chave}", f"Bearer {self.chave} "):
            with self.subTest(authorization=authorization):
                self.assertIsNone(self.auth.extrair_chave(authorization, None))

    def test_tokens_com_controles_sao_rejeitados(self) -> None:
        """Caracteres de controle não podem integrar credenciais HTTP."""
        for controle in ("\x00", "\x01", "\x1f", "\x7f"):
            token = self.chave + controle
            with self.subTest(controle=repr(controle)):
                self.assertIsNone(self.auth.extrair_chave(f"Bearer {token}", None))
                self.assertIsNone(self.auth.extrair_chave(None, token))

    def test_token_no_limite_minimo(self) -> None:
        """O limite inferior de oito caracteres é inclusivo."""
        token = _token(8)
        self.assertEqual(self.auth.extrair_chave(f"Bearer {token}", None), token)
        self.assertEqual(self.auth.extrair_chave(None, token), token)

    def test_token_no_limite_maximo(self) -> None:
        """O limite superior de 512 caracteres é inclusivo."""
        token = _token(512)
        self.assertEqual(self.auth.extrair_chave(f"Bearer {token}", None), token)
        self.assertEqual(self.auth.extrair_chave(None, token), token)

    def test_token_curto_ou_longo_demais(self) -> None:
        """Comprimentos fora de 8..512 são recusados em ambos os meios."""
        for tamanho in (0, 1, 7, 513):
            token = _token(tamanho)
            with self.subTest(tamanho=tamanho):
                self.assertIsNone(self.auth.extrair_chave(f"Bearer {token}", None))
                self.assertIsNone(self.auth.extrair_chave(None, token))

    def test_cabecalhos_ausentes_ou_vazios(self) -> None:
        """Nenhuma combinação de ausência ou vazio autentica."""
        for authorization, x_api_key in ((None, None), ("", ""), (None, ""), ("", None)):
            with self.subTest(authorization=authorization, x_api_key=x_api_key):
                self.assertIsNone(self.auth.extrair_chave(authorization, x_api_key))

    def test_authorization_sem_bearer(self) -> None:
        """Um token solto ou outro esquema é rejeitado."""
        for authorization in (self.chave, f"Basic {self.chave}", f"Token {self.chave}"):
            with self.subTest(authorization=authorization):
                self.assertIsNone(self.auth.extrair_chave(authorization, None))

    def test_authorization_sem_token(self) -> None:
        """O esquema desacompanhado não autentica."""
        for authorization in ("Bearer", "Bearer ", "Bearer   "):
            with self.subTest(authorization=authorization):
                self.assertIsNone(self.auth.extrair_chave(authorization, None))

    def test_authorization_com_dois_tokens(self) -> None:
        """Mais de um token não pode ser truncado silenciosamente."""
        self.assertIsNone(self.auth.extrair_chave(f"Bearer {self.chave} {_token()}", None))

    def test_authorization_com_separador_nao_http(self) -> None:
        """Tabulação e quebra de linha não substituem o espaço do esquema."""
        for separador in ("\t", "\n", "\r", "\u00a0"):
            with self.subTest(separador=repr(separador)):
                self.assertIsNone(self.auth.extrair_chave(f"Bearer{separador}{self.chave}", None))

    def test_extracao_nao_mantem_estado_entre_chamadas(self) -> None:
        """Extrações inválidas não alteram futuras extrações válidas."""
        self.assertEqual(self.auth.extrair_chave(None, self.chave), self.chave)
        self.assertIsNone(self.auth.extrair_chave(None, None))
        self.assertIsNone(self.auth.extrair_chave(f"Bearer {self.chave}", self.chave + "x"))
        self.assertEqual(self.auth.extrair_chave(f"Bearer {self.chave}", None), self.chave)
