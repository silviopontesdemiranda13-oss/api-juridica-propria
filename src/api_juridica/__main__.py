"""CLI local da API jurídica: servir, trabalhador e criação de chave.

Uso a partir da raiz do projeto::

    PYTHONPATH=src .venv/bin/python -m api_juridica servir --banco base.sqlite3
    PYTHONPATH=src .venv/bin/python -m api_juridica trabalhador --banco base.sqlite3
    PYTHONPATH=src .venv/bin/python -m api_juridica chave-criar --banco base.sqlite3 --nome escritorio

O servidor embutido (wsgiref) serve para uso local e diagnóstico: NÃO expor
à rede nem tratar como implantação de produção.
"""
from __future__ import annotations

import argparse
import logging
import sys

from .composicao import montar
from .seguranca import gerar_chave
from .worker import rodar_ciclo


def _cmd_servir(args: argparse.Namespace) -> int:
    from wsgiref.simple_server import make_server

    composicao = montar(args.banco)
    logging.getLogger(__name__).info(
        "servindo em http://%s:%d (somente uso local)", args.host, args.porta
    )
    try:
        with make_server(args.host, args.porta, composicao.app) as httpd:
            httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        composicao.fechar()
    return 0


def _cmd_trabalhador(args: argparse.Namespace) -> int:
    composicao = montar(args.banco)
    processados = 0
    try:
        for _ in range(max(1, args.ciclos)):
            processados += rodar_ciclo(
                composicao.fila, composicao.banco, composicao.executor, max_jobs=args.max_jobs
            )
    finally:
        composicao.fechar()
    print(f"jobs processados: {processados}")
    return 0


def _cmd_chave_criar(args: argparse.Namespace) -> int:
    composicao = montar(args.banco)
    try:
        chave_plana = gerar_chave()
        info = composicao.banco.chaves.criar(chave_plana, args.nome)
    finally:
        composicao.fechar()
    print(f"chave criada: nome={info.nome} prefixo={info.prefixo}")
    print("guarde-a agora — a chave plana não será exibida de novo:")
    print(chave_plana)
    return 0


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="api_juridica",
        description="API jurídica própria (offline até homologação das fontes).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_servir = sub.add_parser("servir", help="sobe o servidor WSGI local")
    p_servir.add_argument("--banco", required=True, help="caminho do SQLite")
    p_servir.add_argument("--host", default="127.0.0.1", help="padrão 127.0.0.1 (somente local)")
    p_servir.add_argument("--porta", type=int, default=8080)
    p_servir.set_defaults(funcao=_cmd_servir)

    p_trab = sub.add_parser("trabalhador", help="processa jobs pendentes")
    p_trab.add_argument("--banco", required=True, help="caminho do SQLite")
    p_trab.add_argument("--ciclos", type=int, default=1, help="quantos ciclos de fila executar")
    p_trab.add_argument("--max-jobs", type=int, default=None, dest="max_jobs")
    p_trab.set_defaults(funcao=_cmd_trabalhador)

    p_chave = sub.add_parser("chave-criar", help="cria uma chave de API")
    p_chave.add_argument("--banco", required=True, help="caminho do SQLite")
    p_chave.add_argument("--nome", required=True, help="identificação da chave (ex.: escritorio)")
    p_chave.set_defaults(funcao=_cmd_chave_criar)

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = _construir_parser().parse_args(argv)
    return int(args.funcao(args))


if __name__ == "__main__":
    sys.exit(main())
