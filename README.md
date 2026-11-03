# API Jurídica Própria

Repositório privado para desenvolver uma API jurídica independente, orientada à carteira autorizada de um escritório, com proveniência, histórico e integrações homologadas por fonte.

**Estado atual: implementação inicial completa e testada, 100% offline.** O núcleo (CNJ, estados, modelos), a persistência SQLite, a fila de jobs com leases, o outbox, a fachada HTTP WSGI, a reconciliação Astrea e a CLI estão implementados com **457 testes + 180 subtestes** passando. Nenhuma fonte judicial real é consultada: todos os adaptadores exigem transporte injetado e o catálogo de tribunais é deliberadamente vazio até a homologação (P3 do roadmap). Não há cron, deploy público ou monitoramento ativo.

Judit, Escavador e Jusbrasil são referências de funcionalidades documentadas (ver `docs/pesquisa/`), não fontes de código proprietário a copiar.

## Início rápido

```bash
cd api-juridica-propria
python3 -m venv .venv
.venv/bin/pip install pytest openpyxl          # dev; openpyxl só para exportações XLSX
.venv/bin/python -m pytest tests -q            # suíte completa

# CLI local (a partir da raiz do projeto):
PYTHONPATH=src .venv/bin/python -m api_juridica chave-criar --banco base.sqlite3 --nome escritorio
PYTHONPATH=src .venv/bin/python -m api_juridica servir --banco base.sqlite3 --porta 8080
PYTHONPATH=src .venv/bin/python -m api_juridica trabalhador --banco base.sqlite3
```

O servidor embutido (wsgiref) é para uso local e diagnóstico — não expor à rede.

## Mapa dos módulos

| Módulo | Responsabilidade |
|---|---|
| `cnj.py` | Validação CNJ (formato + DV, ASCII estrito); literal preservado; sem "reparo" |
| `estados.py` | Execução × cobertura; combinação que nunca infla o achado |
| `modelos.py` | Observação imutável com proveniência completa; `Parte` com origem do documento |
| `seguranca.py` | Hash de chaves (SHA-256) e comparação em tempo constante |
| `store.py` | SQLite/WAL, migrações idempotentes, repositórios, backup; integridade nunca engolida |
| `jobs.py` | Fila durável: idempotência pendente, leases com dono (`LeasePerdido`), retentativas limitadas |
| `worker.py` | Consumidor com isolamento por fonte: fonte defeituosa degrada sozinha |
| `outbox.py` | Entrega ao menos uma vez; teto antes do limite; reconfirmação transacional |
| `webhooks.py` | Assinatura HMAC + antirreplay; guarda anti-SSRF (nenhum IP literal) |
| `api/` | Fachada WSGI: autenticação por chave, erros tipados, auditoria |
| `fontes/` | Adaptadores DataJud (paginação verificada), DJEN (publicações) e leitor estrito Astrea |
| `reconciliacao.py` | Conferência exata por CNJ; base vazia recusada; duplicatas preservadas |
| `composicao.py` + `__main__.py` | Montagem completa e CLI local |

## Endpoints (implementados, testados offline)

- `POST /v1/consultas` → 202 + id do job (CNJ validado; 422 se inválido).
- `GET /v1/consultas/{id}` → estado de execução, resultados por fonte e `cobertura_resumida`.
- `GET /v1/processos/{cnj}` → dados locais com proveniência; 404 `nao_armazenado` deixa explícito que ausência local não comprova inexistência.
- `POST /v1/processos/{cnj}/atualizacoes` → 202 + job de atualização.
- `POST /v1/conferencias/astrea` → relatório de conferência com escopo e advertência.
- `GET /saude` → verificação local (sem autenticação).

Todas as demais rotas exigem chave de API (hash armazenado; nunca a chave plana).

## Doutrina inegociável (fixada em testes)

- Erro ≠ vazio: falha vira `INDISPONIVEL`/exceção tipada, jamais lista vazia silenciosa.
- `timed_out`, shard falho, `relation=gte`, CSV malformado e observação inválida nunca viram "completo" nem "não cadastrado".
- Documento de parte só é confirmado quando a própria fonte judicial o expôs.
- Ausência em base/exportação ≠ inexistência de processo.
- Cache, momento da coleta e atualização na origem são campos distintos.
- Uma fonte quebrada degrada a si mesma; nunca o job, as outras fontes ou os dados.
- CNJs são ASCII; dígitos Unicode são rejeitados.

## O que ainda não existe (honesto)

- Homologação de fontes reais (P3): nenhum alias DataJud no catálogo, nenhum transporte real, nenhum webhook enviado. Até lá, jobs concluem com cobertura `nao_verificado`.
- Resolução DNS/rebinding de destinos de webhook: validação mínima offline documentada como pendência de homologação.
- Busca por documento e descoberta de novos processos (P5): dependem de vínculos e fontes comprovados.

## Comece por aqui (documentos de pesquisa e desenho)

1. [Arquitetura](docs/arquitetura.md)
2. [Roadmap e critérios de aceite](docs/roadmap.md)
3. [Comparativo dos fornecedores](docs/pesquisa/comparativo-fornecedores.md)
4. [Judit: contratos e semântica](docs/pesquisa/judit.md)
5. [Fontes oficiais CNJ e limites de uso](docs/pesquisa/fontes-oficiais.md)
6. [Auditoria estática do coletor anterior](docs/pesquisa/codigo-arquitetura.md)
7. [Segurança e privacidade](SECURITY.md)

## Continuar em outra máquina

Com GitHub CLI autenticado em conta com acesso: `gh repo clone silviopontesdemiranda13-oss/api-juridica-propria`.

Este checkout contém implementação, testes e documentação. Não exporta sessões do Hermes, bancos locais, cookies, credenciais ou dados do escritório. O código legado não foi importado; sua auditoria (`docs/pesquisa/codigo-arquitetura.md`) orienta migração seletiva e revisada.

## Segurança e privacidade

Ver `SECURITY.md`. Nada de credenciais, planilhas, autos ou dados de clientes no repositório; fixtures 100% sintéticas. A revisão independente de segurança — 12 achados reproduzidos e corrigidos, cada um com regressão em `tests/test_revisao_seguranca.py` — documenta o padrão de qualidade.

Nenhuma licença de código aberto foi aplicada. Os direitos e termos dos fornecedores e das fontes permanecem independentes da visibilidade privada deste repositório.
