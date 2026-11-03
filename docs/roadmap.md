# Roadmap e critérios de aceite

Estado por item é o do código atual (branch main). "Feito no núcleo novo" significa implementado e testado offline neste repositório — não importa o código legado nem homologa fonte real.

## P0 — Segurança, escopo e base correta

- [ ] Definir carteira autorizada, tribunais/instâncias prioritários e finalidade.
- [ ] Registrar condições de acesso, uso, retenção e compartilhamento de cada fonte; resolver restrições antes de ingestão produtiva.
- [ ] Importar seletivamente o código legado, após revisão de segredos, dados pessoais e direitos de uso; não copiar ambiente, bancos, planilhas ou credenciais.
- [x] Regressão para nome/razão social promovido a identidade judicial confirmada — feito no núcleo novo: `Parte.origem_documento` só confirma documento da própria fonte judicial (`tests/test_modelos.py`); o legado não foi importado.
- [x] Regressão para erro/truncamento transformado em resultado vazio — feito no núcleo novo: estados explícitos de cobertura, `timed_out`/shard falho/`relation=gte`/CSV malformado nunca viram vazio (`tests/test_revisao_seguranca.py`, `tests/test_datajud.py`, `tests/test_astrea.py`).
- [x] Regressão para consulta DataJud truncável sem verificação de total/paginação — feito no núcleo novo: paginação percorre até o total com limites verificados (`fontes/datajud.py`, `tests/test_datajud.py`).
- [x] Leitor Astrea estrito com originais protegidos — feito: coluna `Número`+`Tipo=Processo`, duplicatas preservadas, célula numérica rejeitada, CSV strict (`fontes/astrea.py`).

**Aceite P0:** parcialmente atendido no plano técnico (os defeitos doutrinários têm regressões e correções no núcleo novo). Pendências de gestão: carteira autorizada, termos por fonte e decisão sobre importação do legado.

## P1 — Contratos e persistência

- [x] Schemas versionados de processo, instância, publicação, movimento, observação, vínculo e cobertura — `modelos.py` + `estados.py`; serialização via `para_dict`.
- [x] Validação literal de identificadores; DV não é prova de existência — `cnj.py` (ASCII estrito, sem reparo); documentado nos docstrings.
- [x] Histórico com deduplicação e observações imutáveis — idempotência por (cnj, tipo, hash, fonte); instâncias/partes idempotentes; conflitos de integridade sempre estouram. Vínculos muitos-para-muitos cliente↔processo: pendência (modelagem existe; ingestão de carteira não).
- [x] Migrações, transações, backup e restauração testada — `store.py` + `tests/test_store.py`.

**Aceite P1:** atendido no núcleo novo, com a ressalva dos vínculos de carteira (dependem de dados autorizados).

## P2 — API interna e jobs duráveis

- [x] Contrato HTTP, autenticação, escopos e isolamento — fachada WSGI com chaves hash + auditoria (`api/app.py`, `tests/test_api.py`). OpenAPI publicada: pendência.
- [x] Leitura por CNJ separada de atualização explícita — GET nunca coleta; atualização é job explícito.
- [x] Jobs com idempotência, leases com dono, limites e retentativas — `jobs.py`/`worker.py` + testes de concorrência e `LeasePerdido`.
- [x] Erros tipados e resultados por fonte; paginação testada — `api/erros.py` + resumos por fonte com `relacao_total`.

**Aceite P2:** atendido no núcleo novo (isolamento single-tenant por chave; OpenAPI e cotas globais ficam para antes de multiusuário).

## P3 — Homologação de conectores

- [ ] Confirmar autorização e termos por fonte antes de chamadas reais.
- [ ] Exercitar amostra expressamente autorizada por tribunal/instância/função.
- [ ] Registrar cobertura, data, campos ausentes, paginação, limites e falhas.
- [ ] Preencher o catálogo de aliases DataJud a partir da documentação oficial (o catálogo é deliberadamente vazio).

**Aceite:** cada capacidade anunciada possui evidência rastreável. Sem promessa nacional, percentual de equivalência ou tempo real não medido. **Nada aqui foi iniciado — por decisão de escopo.**

## P4 — Eventos e reconciliação

- [x] Outbox transacional, IDs de evento, assinatura HMAC, antirreplay e retentativas limitadas — `outbox.py`/`webhooks.py` + testes de concorrência e teto.
- [x] Destinos aprovados e proteção SSRF (nenhum IP literal, inclusive formas alternativas); payload mínimo. Entrega REAL não ocorre — `EntregadorWebhook` exige transporte injetado.
- [ ] Monitoramento apenas com autorização de carteira e periodicidade.
- [x] Reconciliação Astrea com exportação atual, escopo e duplicatas preservadas — `reconciliacao.py`; base vazia é recusada; hash da exportação: pendência menor.

**Aceite P4:** infraestrutura pronta e testada offline; produção de eventos e monitoramento dependem de autorização e de fontes homologadas.

## P5 — Expansão condicionada

- [ ] Busca por documento sustentada em vínculo obtido legitimamente.
- [ ] Descoberta de novos processos separada da atualização de CNJs conhecidos.
- [ ] Documentos restritos somente com permissão efetiva e armazenamento protegido.
- [ ] Avaliar fornecedor contratado para lacunas, com custo e cobertura medidos.

**Aceite:** não usar correspondência por nome como prova de documento nem prometer substituição integral sem medições. Publicidade do dado e autorização de uso são verificações distintas. **Nada aqui foi iniciado.**

## Fora do escopo

Contratação de serviços, implantação cloud, migração de contas ou histórico do Hermes, publicação de dados de clientes, consultas reais, abertura de comunicações, ativação de cron e acesso ao Astrea/PDPJ. Esses fluxos exigem autorização e validação próprias.
