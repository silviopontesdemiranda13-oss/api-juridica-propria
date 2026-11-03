# Arquitetura

**Status: implementada em sua maior parte (offline).** As decisões abaixo orientaram o código atual — núcleo, persistência, fila, outbox, fachada WSGI e reconciliação estão implementados e testados; homologação de fontes (P3) e produção de eventos permanecem pendências explícitas. As evidências de funcionalidades e restrições dos fornecedores estão nos [pareceres de pesquisa](pesquisa/README.md).

## Fluxo

```text
Carteira autorizada / importação de planilha / integração do escritório
                              |
                       API autenticada
                              |
                 Validação + autorização + job
                              |
                  Worker + adaptadores por fonte
                              |
            Observações versionadas + dados normalizados
                              |
            Histórico / busca / reconciliação / outbox
                              |
                      Relatório / webhook
```

## Componentes

| Camada | Responsabilidade | Limite |
|---|---|---|
| API | Autenticação, escopos, validação e paginação | Uma leitura não inicia coleta silenciosa |
| Jobs | Persistência, idempotência, lease, retomada e retentativas limitadas | Não declarar sucesso se uma fonte obrigatória falhou |
| Adaptadores | Contrato, autenticação, paginação e limites por fonte | Habilitados apenas com acesso e uso permitidos |
| Observações | Origem, ID externo, conteúdo autorizado, hash e versão | Dados pessoais não entram no Git |
| Modelo normalizado | Processo, instância, movimento, publicação e vínculo | Não inventar campos ausentes nem unir homônimos |
| Histórico | Comparação de versões e preservação de conflitos | Correção de um registro não é necessariamente novo andamento |
| Outbox | Entrega de eventos após persistência transacional | Entrega ao menos uma vez; consumidor deduplica por evento |
| Reconciliação | Comparação exata por CNJ com entrada Astrea identificada | Não cria nem altera cadastros remotamente |

## Contrato inicial sugerido

- `POST /v1/consultas`: cria job; retorna `202` e identificador.
- `GET /v1/consultas/{id}`: estado da execução, resultados, erros e cobertura.
- `GET /v1/processos/{cnj}`: dados já armazenados, preservando fontes e instâncias.
- `POST /v1/processos/{cnj}/atualizacoes`: atualização explicitamente solicitada.
- `POST /v1/conferencias/astrea`: compara entradas autorizadas e imutáveis.
- Monitoramentos, busca por documento e webhooks: fases posteriores, sujeitas aos critérios do roadmap.

As rotas não afirmam compatibilidade já implementada com APIs comerciais. Adaptadores de contratos documentados poderão ser avaliados separadamente.

## Semântica dos resultados

Separar **execução** (`pendente`, `em_execucao`, `concluida`, `falhou`, `cancelada`) de **cobertura por fonte** (`nao_verificado`, `nao_autorizado`, `indisponivel`, `parcial`, `completo_no_escopo`). Uma execução concluída pode ter cobertura parcial; `nao_localizado_no_escopo` não é prova de inexistência nacional.

Toda observação deve carregar fonte, ID original, tribunal/instância quando disponíveis, filtros, janela, páginas/cursor, instante de coleta, atualização declarada na origem quando conhecida e versão do adaptador. Preservar o token recebido e validar formato e dígitos antes de consultas; não reparar identificadores por inferência.

Nome observado, pessoa identificada e vínculo pessoa–processo são entidades distintas. Inferência, quando autorizada, precisa de rótulo e evidência próprios; nunca recebe a mesma classificação de um documento efetivamente identificado na fonte judicial.

## Persistência e execução

Python é a base candidata. O MVP interno pode avaliar SQLite em armazenamento persistente com escrita controlada, migrações, integridade e restauração testada. Concorrência e múltiplos usuários justificam avaliar PostgreSQL. Fila em banco pode ser suficiente inicialmente; não introduzir infraestrutura distribuída sem necessidade medida.

Configuração e segredos ficam fora do código. Não criar serviços cloud, agendadores ou endpoints públicos como efeito colateral de preparar o repositório. Recepção de webhooks exige um destino HTTPS aprovado e efetivamente acessível; um processo local não cria uma URL pública.

## Segurança obrigatória antes de produção

Autorização por cliente/recurso, minimização, retenção, isolamento, logs sem segredos, cópias protegidas e auditoria. Webhooks precisam de assinatura, proteção contra replay, limites e bloqueio de SSRF, inclusive redirects e DNS. Dados brutos são armazenados somente quando necessários e permitidos. Não automatizar abertura de comunicações com efeitos processuais como teste de integração.
