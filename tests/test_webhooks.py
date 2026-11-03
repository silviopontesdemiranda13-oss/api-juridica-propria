"""Testes offline de assinatura, janela temporal e destinos de webhooks."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from importlib import import_module
from unittest import TestCase
from unittest.mock import patch

from api_juridica.estados import EstadoCobertura
from api_juridica.modelos import Evento, para_dict
from uteis import cnj_sintetico


class TestWebhooks(TestCase):
    """Exercita as primitivas sem resolver DNS nem abrir conexões."""

    def setUp(self) -> None:
        """Cria uma chave efêmera e carrega o módulo sob teste."""
        self.webhooks = import_module("api_juridica.webhooks")
        self.chave = secrets.token_bytes(32)
        self.corpo = '{"ação":"intimação"}'.encode("utf-8")
        self.timestamp = 1_700_000_000

    def _evento(self) -> Evento:
        """Monta evento fictício com valores que exigem serialização."""
        momento = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
        return Evento.criar(
            tipo="processo.atualizado",
            cnj=cnj_sintetico(seq=321),
            payload={
                "z": [3, 1],
                "ação": "intimação",
                "a": {"estado": EstadoCobertura.COMPLETO_NO_ESCOPO, "em": momento},
            },
            criado_em=momento,
        )

    def test_assinar_deterministico_com_hmac_sha256_independente(self) -> None:
        """Confere o protocolo com cálculo independente da assinatura."""
        mensagem = str(self.timestamp).encode("ascii") + b"." + self.corpo
        esperado = hmac.new(self.chave, mensagem, hashlib.sha256).hexdigest()
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        self.assertEqual(header, f"t={self.timestamp},v1={esperado}")
        self.assertEqual(header, self.webhooks.assinar(self.chave, self.corpo, self.timestamp))

    def test_assinar_aceita_chave_texto_em_utf8(self) -> None:
        """Texto e seus bytes UTF-8 representam a mesma chave."""
        chave = secrets.token_hex(32) + "çã"
        self.assertEqual(
            self.webhooks.assinar(chave, self.corpo, self.timestamp),
            self.webhooks.assinar(chave.encode("utf-8"), self.corpo, self.timestamp),
        )

    def test_assinar_preserva_timestamp_zero(self) -> None:
        """Zero explícito não é substituído pelo relógio atual."""
        header = self.webhooks.assinar(self.chave, self.corpo, timestamp=0)
        self.assertTrue(header.startswith("t=0,v1="))
        self.assertEqual(self.webhooks.verificar(self.chave, self.corpo, header, agora=0), (True, "ok"))

    def test_assinar_usa_relogio_inteiro_por_padrao(self) -> None:
        """O timestamp padrão descarta a parte fracionária do relógio."""
        with patch("api_juridica.webhooks.time.time", return_value=self.timestamp + 0.9):
            header = self.webhooks.assinar(self.chave, self.corpo)
        self.assertEqual(header, self.webhooks.assinar(self.chave, self.corpo, self.timestamp))

    def test_verificar_aceita_header_recem_gerado(self) -> None:
        """Corpo e assinatura íntegros são aceitos na janela."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        self.assertEqual(
            self.webhooks.verificar(self.chave, self.corpo, header, agora=self.timestamp),
            (True, "ok"),
        )

    def test_verificar_usa_relogio_por_padrao(self) -> None:
        """A ausência de agora usa o relógio corrente."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        with patch("api_juridica.webhooks.time.time", return_value=self.timestamp + 0.9):
            self.assertEqual(self.webhooks.verificar(self.chave, self.corpo, header), (True, "ok"))

    def test_verificar_rejeita_corpo_alterado(self) -> None:
        """Qualquer alteração no corpo invalida a assinatura."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        self.assertEqual(
            self.webhooks.verificar(self.chave, self.corpo + b" ", header, agora=self.timestamp),
            (False, "assinatura não confere"),
        )

    def test_verificar_rejeita_outra_chave(self) -> None:
        """Uma chave diferente não autentica o evento."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        self.assertEqual(
            self.webhooks.verificar(secrets.token_bytes(32), self.corpo, header, agora=self.timestamp),
            (False, "assinatura não confere"),
        )

    def test_verificar_autentica_timestamp(self) -> None:
        """Alterar apenas o timestamp também invalida o HMAC."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        adulterado = header.replace(f"t={self.timestamp}", f"t={self.timestamp + 1}")
        self.assertEqual(
            self.webhooks.verificar(self.chave, self.corpo, adulterado, agora=self.timestamp),
            (False, "assinatura não confere"),
        )

    def test_verificar_rejeita_passado_e_futuro_fora_da_janela(self) -> None:
        """A proteção temporal vale nas duas direções."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        for deslocamento in (-301, 301):
            with self.subTest(deslocamento=deslocamento):
                self.assertEqual(
                    self.webhooks.verificar(
                        self.chave, self.corpo, header, agora=self.timestamp + deslocamento
                    ),
                    (False, "timestamp fora da janela"),
                )

    def test_verificar_inclui_limites_da_janela(self) -> None:
        """A distância exatamente igual à tolerância é aceita."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        for deslocamento in (-300, 300):
            with self.subTest(deslocamento=deslocamento):
                self.assertEqual(
                    self.webhooks.verificar(
                        self.chave, self.corpo, header, agora=self.timestamp + deslocamento
                    ),
                    (True, "ok"),
                )

    def test_verificar_respeita_tolerancia_customizada(self) -> None:
        """O chamador pode aumentar ou reduzir a janela temporal."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        for tolerancia, deslocamento, esperado in (
            (600, 600, (True, "ok")),
            (599, 600, (False, "timestamp fora da janela")),
            (0, 0, (True, "ok")),
            (0, 1, (False, "timestamp fora da janela")),
        ):
            with self.subTest(tolerancia=tolerancia, deslocamento=deslocamento):
                self.assertEqual(
                    self.webhooks.verificar(
                        self.chave, self.corpo, header,
                        tolerancia_segundos=tolerancia, agora=self.timestamp + deslocamento,
                    ),
                    esperado,
                )

    def test_verificar_rejeita_tabela_de_headers_malformados(self) -> None:
        """A sintaxe é exata, sem campos extras nem assinatura inválida."""
        valido = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        assinatura = valido.split(",v1=", 1)[1]
        headers = (
            "",
            f"t={self.timestamp}",
            f"v1={assinatura}",
            f"t=abc,v1={assinatura}",
            f"t=1.5,v1={assinatura}",
            f"t=+{self.timestamp},v1={assinatura}",
            f"t=١,v1={assinatura}",
            valido + ",lixo=1",
            valido + f",t={self.timestamp}",
            valido + f",v1={assinatura}",
            f"v1={assinatura},t={self.timestamp}",
            " " + valido,
            valido + "\n",
            valido.replace(",v1=", ", v1="),
            f"t={self.timestamp},v1=",
            f"t={self.timestamp},v1={'g' * 64}",
            f"t={self.timestamp},v1={'a' * 63}",
            f"t={self.timestamp},v1={'a' * 65}",
            f"t={self.timestamp},v1={'A' * 64}",
        )
        for header in headers:
            with self.subTest(header=header):
                self.assertEqual(
                    self.webhooks.verificar(self.chave, self.corpo, header, agora=self.timestamp),
                    (False, "header malformado"),
                )

    def test_verificar_rejeita_timestamp_grande_sem_propagar_erro(self) -> None:
        """Inteiros excessivos não escapam como erro de conversão."""
        header = f"t={'9' * 5000},v1={'a' * 64}"
        self.assertEqual(
            self.webhooks.verificar(self.chave, self.corpo, header, agora=self.timestamp),
            (False, "header malformado"),
        )

    def test_verificar_compara_assinatura_em_tempo_constante(self) -> None:
        """A comparação criptográfica usa compare_digest."""
        header = self.webhooks.assinar(self.chave, self.corpo, self.timestamp)
        with patch("api_juridica.webhooks.hmac.compare_digest", wraps=hmac.compare_digest) as comparar:
            self.assertEqual(
                self.webhooks.verificar(self.chave, self.corpo, header, agora=self.timestamp),
                (True, "ok"),
            )
        comparar.assert_called_once()

    def test_validar_destino_aceita_tabela_publica_https(self) -> None:
        """HTTPS público aceita caminho, consulta e porta 443 explícita.

        IP literal — inclusive público — não é destino válido: webhooks
        devem apontar para hostnames.
        """
        urls = (
            "https://api.exemplo.com.br/webhooks",
            "https://exemplo.com:443/x",
            "https://exemplo.com.br/a?b=1",
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.webhooks.validar_destino(url), (True, "ok"))

    def test_validar_destino_bloqueia_tabela_ssrf(self) -> None:
        """Cada restrição possui motivo estável e específico."""
        casos = (
            ("http://exemplo.com/x", "esquema deve ser https"),
            ("http://localhost", "esquema deve ser https"),
            ("HTTPS://exemplo.com/x", "esquema deve ser https"),
            ("https:///x", "hostname vazio"),
            ("https://", "hostname vazio"),
            ("https://localhost/x", "localhost não é permitido"),
            ("https://LOCALHOST./x", "localhost não é permitido"),
            ("https://10.0.0.1", "IP literal não é permitido; use hostname https"),
            ("https://172.16.0.1", "IP literal não é permitido; use hostname https"),
            ("https://192.168.0.1", "IP literal não é permitido; use hostname https"),
            ("https://127.0.0.1", "IP literal não é permitido; use hostname https"),
            ("https://169.254.1.1", "IP literal não é permitido; use hostname https"),
            ("https://0.0.0.0", "IP literal não é permitido; use hostname https"),
            ("https://224.0.0.1", "IP literal não é permitido; use hostname https"),
            ("https://240.0.0.1", "IP literal não é permitido; use hostname https"),
            ("https://[::1]/x", "IP literal não é permitido; use hostname https"),
            ("https://[fe80::1]/x", "IP literal não é permitido; use hostname https"),
            ("https://[fc00::1]/x", "IP literal não é permitido; use hostname https"),
            ("https://[::]/x", "IP literal não é permitido; use hostname https"),
            ("https://[ff02::1]/x", "IP literal não é permitido; use hostname https"),
            ("https://[2606:4700:4700::1111]/x", "IP literal não é permitido; use hostname https"),
            ("https://[::ffff:127.0.0.1]/x", "IP literal não é permitido; use hostname https"),
            ("https://2130706433/x", "IP literal não é permitido; use hostname https"),
            ("https://127.1/x", "IP literal não é permitido; use hostname https"),
            ("https://0x7f000001/x", "IP literal não é permitido; use hostname https"),
            ("https://0177.0.0.1/x", "IP literal não é permitido; use hostname https"),
            ("https://8.8.8.8/x", "IP literal não é permitido; use hostname https"),
            ("https://user:pass@exemplo.com/x", "credenciais na URL não são permitidas"),
            ("https://@exemplo.com/x", "credenciais na URL não são permitidas"),
            ("https://exemplo.com/x#frag", "fragmento não é permitido"),
            ("https://exemplo.com/x#", "fragmento não é permitido"),
            ("https://exemplo.com:8080/x", "porta deve ser 443"),
            ("https://exemplo.com:/x", "porta deve ser 443"),
            ("https://exemplo.com:abc/x", "porta deve ser 443"),
            ("https://exemplo.com:65536/x", "porta deve ser 443"),
            ("https://[::1/x", "URL malformada"),
            ("https://exem\nplo.com/x", "URL malformada"),
            ("https://exemplo.com\\x", "URL malformada"),
            ("https://[2606:4700:4700::1111]lixo/x", "URL malformada"),
        )
        for url, motivo in casos:
            with self.subTest(url=url):
                self.assertEqual(self.webhooks.validar_destino(url), (False, motivo))

    def test_validar_destino_documenta_limite_offline(self) -> None:
        """A docstring registra a validação DNS pendente de homologação."""
        documentacao = self.webhooks.validar_destino.__doc__ or ""
        for trecho in ("DNS", "privado", "runtime", "homologação", "offline"):
            with self.subTest(trecho=trecho):
                self.assertIn(trecho, documentacao)

    def test_montar_envio_serializa_e_assina_corpo_exato(self) -> None:
        """O corpo canônico enviado é exatamente o autenticado pelo HMAC."""
        evento = self._evento()
        url = "https://api.exemplo.com.br/webhooks"
        envio = self.webhooks.montar_envio(url, evento, self.chave, agora=self.timestamp)
        corpo = json.dumps(
            para_dict(evento), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        digest = hmac.new(
            self.chave, str(self.timestamp).encode("ascii") + b"." + corpo, hashlib.sha256
        ).hexdigest()
        self.assertIsInstance(envio["corpo"], bytes)
        self.assertEqual(envio, {
            "url": url,
            "corpo": corpo,
            "cabecalhos": {
                "Content-Type": "application/json",
                "X-Api-Juridica-Evento-Id": evento.id,
                "X-Api-Juridica-Assinatura": f"t={self.timestamp},v1={digest}",
            },
        })
        self.assertIn("intimação".encode("utf-8"), envio["corpo"])
        self.assertNotIn(b"\\u", envio["corpo"])
        self.assertEqual(
            self.webhooks.verificar(
                self.chave, envio["corpo"], envio["cabecalhos"]["X-Api-Juridica-Assinatura"],
                agora=self.timestamp,
            ),
            (True, "ok"),
        )

    def test_montar_envio_preserva_evento_sem_cnj(self) -> None:
        """Eventos globais preservam CNJ nulo e payload vazio."""
        evento = Evento.criar(tipo="sistema.atualizado")
        envio = self.webhooks.montar_envio(
            "https://exemplo.com/x", evento, self.chave, agora=0
        )
        self.assertEqual(json.loads(envio["corpo"]), para_dict(evento))
        self.assertTrue(envio["cabecalhos"]["X-Api-Juridica-Assinatura"].startswith("t=0,v1="))

    def test_montar_envio_usa_relogio_quando_agora_ausente(self) -> None:
        """A assinatura usa o relógio padrão quando agora não é fornecido."""
        with patch("api_juridica.webhooks.time.time", return_value=self.timestamp + 0.9):
            envio = self.webhooks.montar_envio("https://exemplo.com/x", self._evento(), self.chave)
        self.assertTrue(
            envio["cabecalhos"]["X-Api-Juridica-Assinatura"].startswith(f"t={self.timestamp},v1=")
        )

    def test_montar_envio_rejeita_destino_com_motivo(self) -> None:
        """Destinos inválidos geram ValueError com o motivo da guarda."""
        with self.assertRaisesRegex(ValueError, "^esquema deve ser https$"):
            self.webhooks.montar_envio("http://exemplo.com/x", self._evento(), self.chave)

    def test_montar_envio_nao_resolve_dns_nem_abre_conexao(self) -> None:
        """Montar o envio não realiza transporte nem resolução de nomes."""
        with (
            patch("socket.getaddrinfo", side_effect=AssertionError("DNS proibido")) as dns,
            patch("socket.create_connection", side_effect=AssertionError("conexão proibida")) as conectar,
            patch("socket.socket", side_effect=AssertionError("socket proibido")) as abrir,
        ):
            envio = self.webhooks.montar_envio(
                "https://api.exemplo.com.br/webhooks", self._evento(), self.chave,
                agora=self.timestamp,
            )
        self.assertIsInstance(envio["corpo"], bytes)
        dns.assert_not_called()
        conectar.assert_not_called()
        abrir.assert_not_called()
