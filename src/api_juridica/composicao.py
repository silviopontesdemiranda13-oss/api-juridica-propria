"""Composição: liga banco real, fila, executor e conferência à aplicação WSGI.

Nenhum adaptador de fonte é ativado por padrão: até a homologação de cada
fonte (P3 do roadmap), jobs concluem com cobertura ``nao_verificada`` —
honesto por construção, sem fingir coleta que não existe.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .api.app import Aplicacao, ObservacoesLeitura, ProcessosLeitura
from .fontes.astrea import ler_exportacao
from .jobs import FilaJobs
from .reconciliacao import conferir_com_banco
from .store import Banco
from .worker import ExecutorComposto


@dataclass
class RepositorioLeituraDoBanco:
    """Encaixa os repositórios concretos do Banco no protocolo da API.

    Atributos de protocolo são invariantes; este adaptador declara os tipos
    do protocolo sem perder a verificação estática.
    """

    observacoes: ObservacoesLeitura
    processos: ProcessosLeitura


class ConferenciaArquivo:
    """Adapta a reconciliação ao protocolo da API (arquivo + aba)."""

    def __init__(self, banco: Banco) -> None:
        self._banco = banco

    def conferir_arquivo(self, caminho: str, aba: str | None = None):
        """Lê a exportação e confere contra os CNJs conhecidos do banco."""
        exportacao = ler_exportacao(Path(caminho), aba)
        return conferir_com_banco(exportacao, self._banco)


@dataclass
class Composicao:
    """Aplicação montada com seus serviços; o chamador é dono do fechamento."""

    app: Aplicacao
    banco: Banco
    fila: FilaJobs
    executor: ExecutorComposto

    def fechar(self) -> None:
        """Fecha o banco; idempotente."""
        self.banco.fechar()


def montar(
    caminho_banco: Path | str,
    adaptadores: dict[str, object] | None = None,
    limite_corpo_bytes: int = 1_048_576,
) -> Composicao:
    """Monta a aplicação sobre um banco real.

    Importar este módulo importa ``jobs`` e registra a migração da tabela de
    jobs no banco. Adaptadores de fontes só entram quando explicitamente
    passados — e, em produção, somente após homologação de acesso e uso.
    """
    banco = Banco(caminho_banco)
    try:
        fila = FilaJobs(banco)
        executor = ExecutorComposto(adaptadores or {})
        app = Aplicacao(
            repositorio=RepositorioLeituraDoBanco(
                observacoes=banco.observacoes, processos=banco.processos
            ),
            fila=fila,
            conferidor=ConferenciaArquivo(banco),
            chaves=banco.chaves,
            auditoria=banco.auditoria,
            limite_corpo_bytes=limite_corpo_bytes,
        )
    except Exception:
        banco.fechar()
        raise
    return Composicao(app=app, banco=banco, fila=fila, executor=executor)
