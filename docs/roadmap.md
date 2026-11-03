# Roadmap e critérios de aceite

Nenhum item de implementação abaixo foi concluído apenas pela criação deste repositório. Os relatórios descrevem pesquisa e inspeção estática; não são homologação de fontes.

## P0 — Segurança, escopo e base correta

- [ ] Definir carteira autorizada, tribunais/instâncias prioritários e finalidade.
- [ ] Registrar condições de acesso, uso, retenção e compartilhamento de cada fonte; resolver restrições antes de ingestão produtiva.
- [ ] Importar seletivamente o código legado, após revisão de segredos, dados pessoais e direitos de uso; não copiar ambiente, bancos, planilhas ou credenciais.
- [ ] Criar regressão para nome/razão social promovido a identidade judicial confirmada.
- [ ] Criar regressão para erro/truncamento transformado em resultado vazio.
- [ ] Criar regressão para consulta DataJud truncável sem verificação de total/paginação.
- [ ] Consolidar leitor Astrea estrito e proteger originais contra sobrescrita.

**Aceite:** testes offline demonstram os defeitos e suas correções; ausência, falha, parcialidade e não verificação são distinguíveis. O código importado tem proveniência e não acessa fontes reais no teste padrão.

## P1 — Contratos e persistência

- [ ] Schemas versionados de processo, instância, publicação, movimento, observação, vínculo e cobertura.
- [ ] Validação literal de identificadores; DV não é prova de existência.
- [ ] Histórico com deduplicação, correções, conflitos e vínculos muitos-para-muitos.
- [ ] Migrações, transações, backup e restauração testada.

**Aceite:** replay não duplica eventos; correções não são descartadas; graus/fontes e homônimos não são fundidos; timestamps têm significado explícito.

## P2 — API interna e jobs duráveis

- [ ] Contrato OpenAPI, autenticação, escopos e isolamento.
- [ ] Leitura por CNJ separada de atualização explícita.
- [ ] Jobs com idempotência, leases, checkpoints, limites e retentativas.
- [ ] Erros tipados e resultados por fonte; paginação e cotas testadas.

**Aceite:** reinício do worker não perde trabalho; chamadas repetidas são controladas; usuário sem permissão não lê recursos de outro cliente; GET não aciona coleta silenciosa.

## P3 — Homologação de conectores

- [ ] Confirmar autorização e termos por fonte antes de chamadas reais.
- [ ] Exercitar amostra expressamente autorizada por tribunal/instância/função.
- [ ] Registrar cobertura, data, campos ausentes, paginação, limites e falhas.
- [ ] Distinguir teste de contrato com fixtures de integração real.

**Aceite:** cada capacidade anunciada possui evidência rastreável. Sem promessa nacional, percentual de equivalência ou tempo real não medido.

## P4 — Eventos e reconciliação

- [ ] Outbox transacional, IDs de evento, assinatura, antirreplay e retentativas limitadas.
- [ ] Destinos aprovados e proteção SSRF; payload mínimo.
- [ ] Monitoramento apenas com autorização de carteira e periodicidade.
- [ ] Reconciliação Astrea com exportação atual, escopo, filtros/permissões e hash.

**Aceite:** duplicatas e reprocessamentos não geram falsas novidades; falha de entrega é observável; base Astrea ausente/incompleta não produz falsa ausência de cadastro. Nenhuma alteração remota automática.

## P5 — Expansão condicionada

- [ ] Busca por documento sustentada em vínculo obtido legitimamente.
- [ ] Descoberta de novos processos separada da atualização de CNJs conhecidos.
- [ ] Documentos restritos somente com permissão efetiva e armazenamento protegido.
- [ ] Avaliar fornecedor contratado para lacunas, com custo e cobertura medidos.

**Aceite:** não usar correspondência por nome como prova de documento nem prometer substituição integral sem medições. Publicidade do dado e autorização de uso são verificações distintas.

## Fora do escopo da criação do repositório

Contratação de serviços, implantação cloud, migração de contas ou histórico do Hermes, publicação de dados de clientes, consultas reais, abertura de comunicações, ativação de cron e acesso ao Astrea/PDPJ. Esses fluxos exigem autorização e validação próprias.
