"""Testes de contrato da fachada HTTP WSGI, sem rede ou servidor real."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib import import_module
from io import BytesIO
from typing import Any, cast
from unittest import TestCase
from uuid import UUID
from wsgiref.validate import validator

from api_juridica.cnj import validar
from api_juridica.api.erros import fila_indisponivel
from api_juridica.estados import EstadoCobertura, EstadoExecucao
from api_juridica.modelos import (
    ChaveApiInfo,
    Instancia,
    Observacao,
    PedidoConsulta,
    Proveniencia,
    RelatorioConferencia,
    ResultadoConferencia,
    ResultadoFonte,
    VisaoJob,
    agora_utc,
    para_dict,
)
from cliente_teste import ClienteTeste, RespostaTeste
from uteis import cnj_com_dv_errado, cnj_sintetico

CHAVE_TESTE = "ak_teste123456789"
MOMENTO = datetime(2026, 1, 1, tzinfo=timezone.utc)


class ObservacoesFake:
    """Mantém observações sintéticas e registra as buscas efetuadas."""

    def __init__(self) -> None:
        self.itens: list[Observacao] = []
        self.consultados: list[str] = []
        self.excecao: Exception | None = None

    def por_cnj(self, cnj: str) -> list[Observacao]:
        """Devolve apenas as observações do número normalizado informado."""
        if self.excecao is not None:
            raise self.excecao
        self.consultados.append(cnj)
        return [item for item in self.itens if item.cnj == cnj]


class ProcessosFake:
    """Representa as instâncias locais de um processo sintético."""

    def __init__(self) -> None:
        self.itens: list[Instancia] = []
        self.consultados: list[str] = []

    def instancias(self, cnj: str) -> list[Instancia]:
        """Captura o CNJ pesquisado e devolve as instâncias configuradas."""
        self.consultados.append(cnj)
        return list(self.itens)


class RepositorioFake:
    """Agrupa os dois acessos de leitura usados pela fachada."""

    def __init__(self) -> None:
        self.observacoes = ObservacoesFake()
        self.processos = ProcessosFake()


class FilaFake:
    """Captura pedidos e permite configurar visões de jobs."""

    def __init__(self) -> None:
        self.pedidos: list[PedidoConsulta] = []
        self.jobs: dict[str, VisaoJob] = {}
        self.excecao: Exception | None = None

    def submeter(self, pedido: PedidoConsulta) -> str:
        """Registra o pedido sem executar qualquer consulta externa."""
        if self.excecao is not None:
            raise self.excecao
        self.pedidos.append(pedido)
        return f"job-{len(self.pedidos)}"

    def obter(self, id: str) -> VisaoJob | None:
        """Busca uma visão de job previamente configurada."""
        return self.jobs.get(id)


class ConferidorFake:
    """Devolve um relatório real ou uma exceção configurada, sem ler disco."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str | None]] = []
        self.excecao: Exception | None = None
        self.relatorio = RelatorioConferencia(
            gerado_em=MOMENTO,
            caminho_arquivo="exportacao-sintetica.csv",
            aba=None,
            escopo="Exportação sintética offline",
            total_esperados=0,
            cadastrados=0,
            nao_cadastrados=0,
            entradas_duplicadas=0,
            entradas_invalidas=0,
            entradas=(),
        )

    def conferir_arquivo(self, caminho: str, aba: str | None) -> RelatorioConferencia:
        """Registra os argumentos exatos recebidos pela conferência."""
        self.chamadas.append((caminho, aba))
        if self.excecao is not None:
            raise self.excecao
        return self.relatorio


class ChavesFake:
    """Reconhece somente a chave sintética do cliente de testes."""

    def __init__(self) -> None:
        self.consultadas: list[str] = []
        self.info = ChaveApiInfo(
            id="chave-sintetica",
            nome="integracao-teste",
            prefixo="ak_teste",
            hash_sha256="0" * 64,
            criada_em=MOMENTO,
        )

    def validar(self, chave_plana: str) -> ChaveApiInfo | None:
        """Devolve os metadados apenas para a credencial reconhecida."""
        self.consultadas.append(chave_plana)
        return self.info if chave_plana == CHAVE_TESTE else None


class AuditoriaFake:
    """Espiona ações autenticadas e simula indisponibilidade do registro."""

    def __init__(self) -> None:
        self.registros: list[tuple[str, str, dict[str, Any] | None, datetime | None]] = []
        self.excecao: Exception | None = None

    def registrar(
        self, acao: str, ator: str, detalhes: dict[str, Any] | None = None,
        em: datetime | None = None,
    ) -> None:
        """Captura argumentos posicionais ou nomeados com seus padrões reais."""
        if self.excecao is not None:
            raise self.excecao
        self.registros.append((acao, ator, detalhes, em))


class TestApi(TestCase):
    """Exercita a aplicação real por meio do contrato WSGI completo."""

    def setUp(self) -> None:
        """Isola todas as dependências e cria um novo cliente em memória."""
        self.modulo = import_module("api_juridica.api.app")
        self.repositorio = RepositorioFake()
        self.fila = FilaFake()
        self.conferidor = ConferidorFake()
        self.chaves = ChavesFake()
        self.app = self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves
        )
        self.cliente = ClienteTeste(self.app)

    def conferir_erro(self, resposta: RespostaTeste, status: int, codigo: str) -> dict[str, Any]:
        """Exige o envelope estável e os cabeçalhos comuns em qualquer erro."""
        self.assertEqual(resposta.status, status)
        self.assertEqual(set(resposta.json()), {"erro"})
        erro = resposta.json()["erro"]
        self.assertEqual(set(erro), {"codigo", "mensagem", "detalhes"})
        self.assertEqual(erro["codigo"], codigo)
        self.assertIsInstance(erro["mensagem"], str)
        self.assertIsInstance(erro["detalhes"], dict)
        self.assertEqual(
            resposta.cabecalhos["Content-Type"], "application/json; charset=utf-8"
        )
        self.assertEqual(UUID(hex=resposta.cabecalhos["X-Request-Id"]).version, 4)
        return erro

    def test_consulta_submete_cnj_normalizado_com_ator_da_chave(self) -> None:
        """O pedido aceito preserva tipo, autoria e instante UTC."""
        cnj = cnj_sintetico()
        antes = agora_utc()
        resposta = self.cliente.requisicao("POST", "/v1/consultas", {"cnj": cnj})
        depois = agora_utc()
        self.assertEqual(resposta.status, 202)
        self.assertEqual(resposta.json(), {
            "id": "job-1",
            "tipo": "consulta_cnj",
            "estado": "pendente",
            "cnj": validar(cnj).normalizado,
        })
        self.assertEqual(len(self.fila.pedidos), 1)
        pedido = self.fila.pedidos[0]
        self.assertIsInstance(pedido, PedidoConsulta)
        self.assertEqual(pedido.cnj, validar(cnj).normalizado)
        self.assertEqual(pedido.tipo, "consulta_cnj")
        self.assertEqual(pedido.criado_por, self.chaves.info.nome)
        self.assertLessEqual(antes, pedido.criado_em)
        self.assertLessEqual(pedido.criado_em, depois)
        self.assertEqual(pedido.criado_em.tzinfo, timezone.utc)

    def test_saude_dispensa_autenticacao_e_validador(self) -> None:
        """A verificação de saúde funciona sem chave ou serviços externos."""
        resposta = self.cliente.requisicao("GET", "/saude", chave=None)
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json(), {"status": "ok"})
        self.assertEqual(self.chaves.consultadas, [])

    def test_rotas_protegidas_sem_chave_retornam_desafio_bearer(self) -> None:
        """A autenticação precede inclusive a identificação de rotas inválidas."""
        for metodo, caminho in (
            ("POST", "/v1/consultas"),
            ("GET", "/v1/consultas/job-1"),
            ("GET", f"/v1/processos/{cnj_sintetico()}"),
            ("POST", f"/v1/processos/{cnj_sintetico()}/atualizacoes"),
            ("POST", "/v1/conferencias/astrea"),
            ("GET", "/rota-inexistente"),
        ):
            with self.subTest(caminho=caminho):
                resposta = self.cliente.requisicao(metodo, caminho, chave=None)
                self.assertEqual(resposta.status, 401)
                self.assertEqual(resposta.cabecalhos["WWW-Authenticate"], "Bearer")
                self.assertEqual(resposta.json(), {
                    "erro": {
                        "codigo": "nao_autenticado",
                        "mensagem": "Autenticação necessária: forneça uma chave de API válida.",
                        "detalhes": {},
                    }
                })
        self.assertEqual(self.fila.pedidos, [])
        self.assertEqual(self.chaves.consultadas, [])

    def test_chave_nao_reconhecida_retorna_401(self) -> None:
        """Uma credencial sintaticamente válida não basta para autenticar."""
        resposta = self.cliente.requisicao(
            "POST", "/v1/consultas", {"cnj": cnj_sintetico()}, chave="ak_invalida123456"
        )
        self.assertEqual(resposta.status, 401)
        self.assertEqual(resposta.json()["erro"]["codigo"], "nao_autenticado")
        self.assertEqual(resposta.cabecalhos["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.chaves.consultadas, ["ak_invalida123456"])
        self.assertEqual(self.fila.pedidos, [])

    def test_autenticacao_aceita_x_api_key(self) -> None:
        """O cabeçalho alternativo é extraído pelo módulo de autenticação."""
        resposta = self.cliente.requisicao(
            "POST", "/v1/consultas", {"cnj": cnj_sintetico()}, chave=None,
            cabecalhos_extras={"HTTP_X_API_KEY": CHAVE_TESTE},
        )
        self.assertEqual(resposta.status, 202)
        self.assertEqual(self.fila.pedidos[0].criado_por, self.chaves.info.nome)

    def test_cabecalhos_de_resposta_e_request_id_unico(self) -> None:
        """Sucessos e erros usam JSON UTF-8 e um UUID4 hexadecimal por chamada."""
        respostas = [
            self.cliente.requisicao("POST", "/v1/consultas", {"cnj": cnj_sintetico()}),
            self.cliente.requisicao("GET", "/desconhecido"),
            self.cliente.requisicao("GET", "/desconhecido", chave=None),
        ]
        ids: set[str] = set()
        for resposta in respostas:
            self.assertEqual(
                resposta.cabecalhos["Content-Type"], "application/json; charset=utf-8"
            )
            self.assertEqual(int(resposta.cabecalhos["Content-Length"]), len(resposta.corpo))
            identificador = resposta.cabecalhos["X-Request-Id"]
            uuid = UUID(hex=identificador)
            self.assertEqual(uuid.hex, identificador)
            self.assertEqual(uuid.version, 4)
            ids.add(identificador)
        self.assertEqual(len(ids), len(respostas))

    def test_consulta_rejeita_dv_errado_com_motivo(self) -> None:
        """A fachada conserva o motivo da validação do domínio, sem submeter."""
        resposta = self.cliente.requisicao(
            "POST", "/v1/consultas", {"cnj": cnj_com_dv_errado()}
        )
        erro = self.conferir_erro(resposta, 422, "cnj_invalido")
        self.assertEqual(erro["detalhes"], {"motivo": "dígito verificador inválido"})
        self.assertEqual(self.fila.pedidos, [])

    def test_consulta_sem_campo_cnj_retorna_corpo_invalido(self) -> None:
        """Um objeto sem o campo obrigatório não chega à fila."""
        resposta = self.cliente.requisicao("POST", "/v1/consultas", {})
        self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(self.fila.pedidos, [])

    def test_consulta_exige_objeto_json(self) -> None:
        """Listas e escalares JSON não são pedidos de consulta."""
        for corpo in ([], [cnj_sintetico()], "texto", 123, True):
            with self.subTest(corpo=corpo):
                resposta = self.cliente.requisicao("POST", "/v1/consultas", corpo)
                self.conferir_erro(resposta, 400, "corpo_invalido")

    def test_consulta_rejeita_json_invalido_ou_utf8_invalido(self) -> None:
        """Falhas de decodificação viram erro 400, nunca traceback."""
        for corpo in (b"nao-json", b"{", b"\xff", b"null", b"{\"cnj\": NaN}"):
            with self.subTest(corpo=corpo):
                resposta = self.cliente.requisicao(
                    "POST", "/v1/consultas", cabecalhos_extras={
                        "wsgi.input": BytesIO(corpo), "CONTENT_LENGTH": str(len(corpo)),
                    },
                )
                self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(self.fila.pedidos, [])

    def test_post_exige_content_type_json(self) -> None:
        """Ausência ou outro tipo de mídia são rejeitados antes da fila."""
        for content_type in (None, "", "text/plain", "application/jsonp"):
            with self.subTest(content_type=content_type):
                resposta = self.cliente.requisicao(
                    "POST", "/v1/consultas", {"cnj": cnj_sintetico()},
                    content_type=content_type,
                )
                self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(self.fila.pedidos, [])

    def test_post_aceita_parametros_do_content_type(self) -> None:
        """Parâmetros de mídia não impedem a leitura de JSON UTF-8."""
        resposta = self.cliente.requisicao(
            "POST", "/v1/consultas", {"cnj": cnj_sintetico()},
            content_type="Application/JSON; charset=utf-8",
        )
        self.assertEqual(resposta.status, 202)

    def test_post_rejeita_corpo_acima_do_limite_antes_de_ler(self) -> None:
        """O tamanho declarado limita a leitura do fluxo de entrada."""
        app = self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves,
            limite_corpo_bytes=4,
        )
        fluxo = BytesIO(b'{"cnj": "texto"}')
        resposta = ClienteTeste(app).requisicao(
            "POST", "/v1/consultas", cabecalhos_extras={
                "wsgi.input": fluxo, "CONTENT_LENGTH": "16",
            },
        )
        erro = self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(erro["detalhes"], {"detalhe": "corpo excede limite"})
        self.assertEqual(fluxo.tell(), 0)

    def test_post_aceita_limite_exato_sem_consumir_bytes_extras(self) -> None:
        """O corpo respeita CONTENT_LENGTH, inclusive no limite inclusivo."""
        corpo = json.dumps({"cnj": cnj_sintetico()}).encode("utf-8")
        app = self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves,
            limite_corpo_bytes=len(corpo),
        )
        fluxo = BytesIO(corpo + b"nao-ler")
        resposta = ClienteTeste(app).requisicao(
            "POST", "/v1/consultas", cabecalhos_extras={
                "wsgi.input": fluxo, "CONTENT_LENGTH": str(len(corpo)),
            },
        )
        self.assertEqual(resposta.status, 202)
        self.assertEqual(fluxo.tell(), len(corpo))

    def test_post_rejeita_content_length_invalido(self) -> None:
        """Comprimentos ausentes, negativos ou malformados não viram falha interna."""
        for tamanho in ("", "-1", "abc", "1.5", "+2"):
            with self.subTest(tamanho=tamanho):
                resposta = self.cliente.requisicao(
                    "POST", "/v1/consultas", {"cnj": cnj_sintetico()},
                    cabecalhos_extras={"CONTENT_LENGTH": tamanho},
                )
                self.conferir_erro(resposta, 400, "corpo_invalido")

    def test_post_sem_wsgi_input_retorna_400(self) -> None:
        """Um ambiente sem fluxo de entrada é tratado sem KeyError público."""
        environ: dict[str, Any] = {
            "REQUEST_METHOD": "POST", "PATH_INFO": "/v1/consultas",
            "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": "2",
            "HTTP_AUTHORIZATION": f"Bearer {CHAVE_TESTE}",
        }
        metadados: list[tuple[str, list[tuple[str, str]]]] = []
        corpo = b"".join(self.app(
            environ, lambda status, cabecalhos: metadados.append((status, cabecalhos))
        ))
        resposta = RespostaTeste(
            int(metadados[0][0].split()[0]), dict(metadados[0][1]), corpo
        )
        self.conferir_erro(resposta, 400, "corpo_invalido")

    def test_job_inclui_resultados_e_cobertura_resumida_parcial(self) -> None:
        """A propriedade calculada acompanha os campos serializados do job."""
        job = VisaoJob(
            id="job-pronto", tipo="consulta_cnj", cnj=validar(cnj_sintetico()).normalizado,
            estado=EstadoExecucao.CONCLUIDA, criado_por=self.chaves.info.nome,
            criado_em=MOMENTO, concluido_em=MOMENTO, tentativas=1,
            resultados=(
                ResultadoFonte("fonte-a", EstadoCobertura.COMPLETO_NO_ESCOPO),
                ResultadoFonte("fonte-b", EstadoCobertura.INDISPONIVEL, erro="indisponível"),
            ),
        )
        self.fila.jobs[job.id] = job
        resposta = self.cliente.requisicao("GET", f"/v1/consultas/{job.id}")
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json(), {**para_dict(job), "cobertura_resumida": "parcial"})

    def test_job_desconhecido_retorna_404_com_identificador(self) -> None:
        """Jobs ausentes são distintos de rotas desconhecidas."""
        resposta = self.cliente.requisicao("GET", "/v1/consultas/job-ausente")
        erro = self.conferir_erro(resposta, 404, "job_nao_encontrado")
        self.assertEqual(erro["detalhes"], {"id": "job-ausente"})

    def test_processo_devolve_observacoes_e_instancias_com_proveniencia(self) -> None:
        """A leitura local serializa os modelos reais e usa o CNJ normalizado."""
        literal = cnj_sintetico()
        cnj = validar(literal).normalizado
        proveniencia = Proveniencia("fonte-sintetica", MOMENTO, "teste-1")
        self.repositorio.observacoes.itens = [
            Observacao.criar(cnj, "capa", {"classe": "sintética"}, proveniencia, MOMENTO),
            Observacao.criar(cnj, "publicacao", {"texto": "Fictício"}, proveniencia, MOMENTO),
        ]
        self.repositorio.processos.itens = [
            Instancia("fonte-sintetica", tribunal="TJXX", grau="1", primeiro_registro=MOMENTO)
        ]
        resposta = self.cliente.requisicao("GET", f"/v1/processos/{literal}")
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json(), {
            "cnj": cnj,
            "instancias": para_dict(self.repositorio.processos.itens),
            "observacoes": para_dict(self.repositorio.observacoes.itens),
            "total_observacoes": 2,
        })
        self.assertEqual(self.repositorio.observacoes.consultados, [cnj])
        self.assertEqual(self.repositorio.processos.consultados, [cnj])

    def test_processo_vazio_nao_afirma_inexistencia(self) -> None:
        """Uma ausência local não é uma conclusão sobre o processo no tribunal."""
        literal = cnj_sintetico()
        resposta = self.cliente.requisicao("GET", f"/v1/processos/{literal}")
        erro = self.conferir_erro(resposta, 404, "nao_armazenado")
        self.assertIn("não comprova inexistência", erro["mensagem"])
        self.assertEqual(erro["detalhes"], {"cnj": validar(literal).normalizado})

    def test_processo_com_apenas_instancias_esta_armazenado(self) -> None:
        """Instâncias sem observações também constituem armazenamento local."""
        self.repositorio.processos.itens = [Instancia("fonte-sintetica", grau="2")]
        resposta = self.cliente.requisicao("GET", f"/v1/processos/{cnj_sintetico()}")
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json()["total_observacoes"], 0)
        self.assertEqual(resposta.json()["observacoes"], [])
        self.assertEqual(resposta.json()["instancias"], para_dict(self.repositorio.processos.itens))

    def test_processo_com_apenas_observacoes_esta_armazenado(self) -> None:
        """Observações sem instâncias também constituem armazenamento local."""
        cnj = validar(cnj_sintetico()).normalizado
        self.repositorio.observacoes.itens = [Observacao.criar(
            cnj, "capa", {}, Proveniencia("fonte-sintetica", MOMENTO, "teste-1"), MOMENTO
        )]
        resposta = self.cliente.requisicao("GET", f"/v1/processos/{cnj}")
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json()["instancias"], [])
        self.assertEqual(resposta.json()["total_observacoes"], 1)

    def test_rotas_de_processo_rejeitam_cnj_invalido(self) -> None:
        """Leitura e atualização recusam DV errado antes de acessar os serviços."""
        cnj = cnj_com_dv_errado()
        for metodo, caminho, corpo in (
            ("GET", f"/v1/processos/{cnj}", None),
            ("POST", f"/v1/processos/{cnj}/atualizacoes", {}),
        ):
            with self.subTest(metodo=metodo):
                resposta = self.cliente.requisicao(metodo, caminho, corpo)
                self.conferir_erro(resposta, 422, "cnj_invalido")
        self.assertEqual(self.repositorio.observacoes.consultados, [])
        self.assertEqual(self.repositorio.processos.consultados, [])
        self.assertEqual(self.fila.pedidos, [])

    def test_atualizacao_submete_job_com_objeto_json_vazio(self) -> None:
        """A atualização não exige campos adicionais além do CNJ da rota."""
        literal = cnj_sintetico()
        resposta = self.cliente.requisicao(
            "POST", f"/v1/processos/{literal}/atualizacoes", {},
            content_type="application/json; charset=utf-8",
        )
        self.assertEqual(resposta.status, 202)
        self.assertEqual(resposta.json(), {
            "id": "job-1", "tipo": "atualizacao_cnj", "estado": "pendente",
            "cnj": validar(literal).normalizado,
        })
        self.assertEqual(self.fila.pedidos[0].tipo, "atualizacao_cnj")
        self.assertEqual(self.fila.pedidos[0].criado_por, self.chaves.info.nome)
        self.assertEqual(self.fila.pedidos[0].cnj, validar(literal).normalizado)

    def test_atualizacao_exige_corpo_json_declarado(self) -> None:
        """Fluxo vazio, objeto não declarado ou escalar não burlam a validação."""
        caminho = f"/v1/processos/{cnj_sintetico()}/atualizacoes"
        for corpo, content_type in (
            (None, None), ({}, None), (None, "application/json"), ([], "application/json")
        ):
            with self.subTest(corpo=corpo, content_type=content_type):
                resposta = self.cliente.requisicao(
                    "POST", caminho, corpo, content_type=content_type
                )
                self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(self.fila.pedidos, [])

    def test_conferencia_devolve_relatorio_real_com_advertencia(self) -> None:
        """O relatório preserva o escopo e a advertência da exportação local."""
        caminho = "exportacao-sintetica.xlsx"
        self.conferidor.relatorio = RelatorioConferencia(
            gerado_em=MOMENTO, caminho_arquivo=caminho, aba="Processos",
            escopo="Aba Processos, dados fictícios", total_esperados=1,
            cadastrados=1, nao_cadastrados=0, entradas_duplicadas=0, entradas_invalidas=0,
            entradas=(ResultadoConferencia(
                validar(cnj_sintetico()).normalizado, "cadastrado", ocorrencias=(2,),
                literal=cnj_sintetico(),
            ),),
        )
        resposta = self.cliente.requisicao(
            "POST", "/v1/conferencias/astrea", {"caminho_arquivo": caminho, "aba": "Processos"}
        )
        self.assertEqual(resposta.status, 200)
        self.assertEqual(resposta.json(), para_dict(self.conferidor.relatorio))
        self.assertIn("não comprova", resposta.json()["advertencia"])
        self.assertEqual(self.conferidor.chamadas, [(caminho, "Processos")])

    def test_conferencia_aceita_aba_nula_ou_omitida(self) -> None:
        """Aba opcional é encaminhada como None, sem normalizar o caminho."""
        caminho = "pasta sintética/exportacao.csv"
        for corpo in ({"caminho_arquivo": caminho}, {"caminho_arquivo": caminho, "aba": None}):
            with self.subTest(corpo=corpo):
                resposta = self.cliente.requisicao("POST", "/v1/conferencias/astrea", corpo)
                self.assertEqual(resposta.status, 200)
                self.assertEqual(self.conferidor.chamadas[-1], (caminho, None))

    def test_conferencia_vazia_preserva_mensagem_em_detalhes(self) -> None:
        """Um ValueError do conferidor é uma exportação vazia tipada."""
        mensagem = "Exportação sintética sem registros na aba informada"
        self.conferidor.excecao = ValueError(mensagem)
        resposta = self.cliente.requisicao(
            "POST", "/v1/conferencias/astrea", {"caminho_arquivo": "vazio.csv"}
        )
        erro = self.conferir_erro(resposta, 422, "exportacao_vazia")
        self.assertEqual(erro["detalhes"], {"detalhe": mensagem})

    def test_conferencia_arquivo_ausente_detalha_caminho(self) -> None:
        """A ausência do arquivo não é confundida com rota inexistente."""
        caminho = "exportacao-nao-encontrada.csv"
        self.conferidor.excecao = FileNotFoundError(caminho)
        resposta = self.cliente.requisicao(
            "POST", "/v1/conferencias/astrea", {"caminho_arquivo": caminho}
        )
        erro = self.conferir_erro(resposta, 404, "recurso_desconhecido")
        self.assertEqual(erro["detalhes"], {"caminho": caminho})

    def test_conferencia_valida_caminho_e_tipo_da_aba(self) -> None:
        """Campos obrigatórios e tipos incorretos não chegam ao conferidor."""
        for corpo in (
            {}, {"caminho_arquivo": None}, {"caminho_arquivo": ""},
            {"caminho_arquivo": 123}, {"caminho_arquivo": "x.csv", "aba": 123}, [],
        ):
            with self.subTest(corpo=corpo):
                resposta = self.cliente.requisicao("POST", "/v1/conferencias/astrea", corpo)
                self.conferir_erro(resposta, 400, "corpo_invalido")
        self.assertEqual(self.conferidor.chamadas, [])

    def test_rota_desconhecida_preserva_caminho_no_404(self) -> None:
        """O roteamento usa o caminho completo, sem aceitar sufixos indevidos."""
        for caminho in ("/inexistente", "/v1/consultas/um/dois", "/saude/extra"):
            with self.subTest(caminho=caminho):
                resposta = self.cliente.requisicao("GET", caminho)
                erro = self.conferir_erro(resposta, 404, "recurso_desconhecido")
                self.assertEqual(erro["detalhes"], {"caminho": caminho})
                self.assertNotIn("Allow", resposta.cabecalhos)

    def test_metodo_errado_retorna_405_com_allow_da_rota(self) -> None:
        """Cada rota declara exatamente os métodos aceitos, antes de ler o corpo."""
        for metodo, caminho, permitido in (
            ("GET", "/v1/consultas", "POST"),
            ("POST", "/v1/consultas/job-1", "GET"),
            ("DELETE", f"/v1/processos/{cnj_sintetico()}", "GET"),
            ("GET", f"/v1/processos/{cnj_sintetico()}/atualizacoes", "POST"),
            ("GET", "/v1/conferencias/astrea", "POST"),
            ("POST", "/saude", "GET"),
        ):
            with self.subTest(metodo=metodo, caminho=caminho):
                resposta = self.cliente.requisicao(metodo, caminho, content_type=None)
                erro = self.conferir_erro(resposta, 405, "metodo_nao_permitido")
                self.assertEqual(erro["detalhes"], {"permitidos": [permitido]})
                self.assertEqual(resposta.cabecalhos["Allow"], permitido)
        self.assertEqual(self.fila.pedidos, [])
        self.assertEqual(self.conferidor.chamadas, [])

    def test_post_desconhecido_nao_e_confundido_com_corpo_invalido(self) -> None:
        """Sem rota correspondente, o corpo não altera o erro de roteamento."""
        resposta = self.cliente.requisicao("POST", "/inexistente", content_type=None)
        self.conferir_erro(resposta, 404, "recurso_desconhecido")

    def test_auditoria_registra_todas_as_rotas_mutantes_com_nome_da_chave(self) -> None:
        """Consultas, atualizações e conferências registram metadados sem a chave plana."""
        auditoria = AuditoriaFake()
        cliente = ClienteTeste(self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves, auditoria=auditoria
        ))
        cnj = cnj_sintetico()
        normalizado = validar(cnj).normalizado
        caminho_atualizacao = f"/v1/processos/{cnj}/atualizacoes"
        respostas = [
            cliente.requisicao("POST", "/v1/consultas", {"cnj": cnj}),
            cliente.requisicao("POST", caminho_atualizacao, {}),
            cliente.requisicao("POST", "/v1/conferencias/astrea", {
                "caminho_arquivo": "exportacao-sintetica.csv", "aba": "Planilha sintética"
            }),
        ]
        self.assertEqual([resposta.status for resposta in respostas], [202, 202, 200])
        self.assertEqual(len(auditoria.registros), 3)
        esperados = [
            ("/v1/consultas", {"cnj": normalizado, "id": "job-1"}),
            (caminho_atualizacao, {"cnj": normalizado, "id": "job-2"}),
            ("/v1/conferencias/astrea", {
                "caminho_arquivo": "exportacao-sintetica.csv", "aba": "Planilha sintética"
            }),
        ]
        for registro, esperado in zip(auditoria.registros, esperados, strict=True):
            acao, ator, detalhes, em = registro
            self.assertEqual((acao, detalhes), esperado)
            self.assertEqual(ator, self.chaves.info.nome)
            self.assertNotIn(CHAVE_TESTE, repr(registro))
            assert em is not None
            self.assertEqual(em.tzinfo, timezone.utc)

    def test_falha_da_auditoria_e_logada_sem_derrubar_resposta(self) -> None:
        """Uma falha auxiliar não desfaz uma operação já aceita pelo domínio."""
        auditoria = AuditoriaFake()
        auditoria.excecao = RuntimeError("auditoria indisponível")
        cliente = ClienteTeste(self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves, auditoria=auditoria
        ))
        for caminho, corpo, status in (
            ("/v1/consultas", {"cnj": cnj_sintetico()}, 202),
            (f"/v1/processos/{cnj_sintetico()}/atualizacoes", {}, 202),
            ("/v1/conferencias/astrea", {"caminho_arquivo": "exportacao.csv"}, 200),
        ):
            with self.subTest(caminho=caminho):
                with self.assertLogs("api_juridica.api.app", level="ERROR") as logs:
                    resposta = cliente.requisicao("POST", caminho, corpo)
                self.assertEqual(resposta.status, status)
                self.assertTrue(any(registro.exc_info for registro in logs.records))
                self.assertNotIn("auditoria indisponível", resposta.corpo.decode("utf-8"))
        self.assertEqual(len(self.fila.pedidos), 2)

    def test_rotas_de_leitura_nao_registram_mutacao(self) -> None:
        """Saúde, busca de processo e acompanhamento de job não são mutações."""
        auditoria = AuditoriaFake()
        cliente = ClienteTeste(self.modulo.Aplicacao(
            self.repositorio, self.fila, self.conferidor, self.chaves, auditoria=auditoria
        ))
        for caminho in ("/saude", "/v1/consultas/ausente", f"/v1/processos/{cnj_sintetico()}"):
            cliente.requisicao("GET", caminho)
        self.assertEqual(auditoria.registros, [])

    def test_falhas_inesperadas_de_handlers_retornam_500_sem_vazar_traceback(self) -> None:
        """Fila, conferidor e repositório são isolados pela mesma barreira WSGI."""
        mensagem = "detalhe interno que não pode ir para o cliente"
        self.fila.excecao = RuntimeError(mensagem)
        self.conferidor.excecao = RuntimeError(mensagem)
        self.repositorio.observacoes.excecao = RuntimeError(mensagem)
        for metodo, caminho, corpo in (
            ("POST", "/v1/consultas", {"cnj": cnj_sintetico()}),
            ("POST", f"/v1/processos/{cnj_sintetico()}/atualizacoes", {}),
            ("POST", "/v1/conferencias/astrea", {"caminho_arquivo": "exportacao.csv"}),
            ("GET", f"/v1/processos/{cnj_sintetico()}", None),
        ):
            with self.subTest(caminho=caminho):
                with self.assertLogs("api_juridica.api.app", level="ERROR") as logs:
                    resposta = self.cliente.requisicao(metodo, caminho, corpo)
                erro = self.conferir_erro(resposta, 500, "erro_interno")
                self.assertEqual(erro["detalhes"], {})
                self.assertNotIn(mensagem, resposta.corpo.decode("utf-8"))
                self.assertNotIn("Traceback", resposta.corpo.decode("utf-8"))
                self.assertTrue(any(registro.exc_info for registro in logs.records))

    def test_falha_na_serializacao_tambem_retorna_500_generico(self) -> None:
        """Um conteúdo não serializável não escapa da fronteira HTTP."""
        cnj = validar(cnj_sintetico()).normalizado
        self.repositorio.observacoes.itens = [Observacao.criar(
            cnj, "capa", {"incompativel": object()},
            Proveniencia("fonte-sintetica", MOMENTO, "teste-1"), MOMENTO,
        )]
        with self.assertLogs("api_juridica.api.app", level="ERROR") as logs:
            resposta = self.cliente.requisicao("GET", f"/v1/processos/{cnj}")
        self.conferir_erro(resposta, 500, "erro_interno")
        self.assertTrue(any(registro.exc_info for registro in logs.records))
        self.assertNotIn("Traceback", resposta.corpo.decode("utf-8"))

    def test_erro_tipado_da_fila_preserva_status_e_detalhes(self) -> None:
        """Um erro operacional já tipado não é reclassificado como erro interno."""
        self.fila.excecao = fila_indisponivel("capacidade sintética atingida")
        with self.assertNoLogs("api_juridica.api.app", level="ERROR"):
            resposta = self.cliente.requisicao(
                "POST", "/v1/consultas", {"cnj": cnj_sintetico()}
            )
        erro = self.conferir_erro(resposta, 503, "fila_indisponivel")
        self.assertEqual(erro["detalhes"], {"motivo": "capacidade sintética atingida"})

    def test_cliente_e_aplicacao_cumprem_validador_wsgi_da_stdlib(self) -> None:
        """O validador PEP 3333 exercita ambiente, callback e iterável em memória."""
        cliente = ClienteTeste(cast(Any, validator(self.app)))
        for metodo, caminho, corpo, chave, esperado in (
            ("GET", "/saude", None, None, 200),
            ("POST", "/v1/consultas", {"cnj": cnj_sintetico()}, CHAVE_TESTE, 202),
            ("GET", "/v1/consultas/job-ausente", None, CHAVE_TESTE, 404),
            ("GET", "/v1/consultas", None, CHAVE_TESTE, 405),
            ("GET", "/v1/consultas/job-ausente", None, None, 401),
        ):
            with self.subTest(caminho=caminho, esperado=esperado):
                resposta = cliente.requisicao(metodo, caminho, corpo, chave=chave)
                self.assertEqual(resposta.status, esperado)
