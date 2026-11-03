# Judit: replicação funcional em uma API independente

## Escopo e conclusão

Pesquisa exclusivamente em documentação pública oficial da Judit. **As descrições de funcionamento e cobertura abaixo são alegações do fornecedor, não benchmarks nem validação independente de resultados.** Foram lidas páginas de documentação e especificações públicas; não foram consultadas pessoas/processos, usadas contas/API keys ou executados exemplos de integração. Nenhuma implementação ou rotina de monitoramento foi criada.

**Conclusão técnica:** é viável construir uma interface e uma orquestração próprias com funcionalidades equivalentes. Isso **não entrega automaticamente a base histórica, os vínculos entre documentos e processos, os coletores nem a cobertura da Judit**. O índice oficial distingue Requests, Tracking e Lawsuits e publica especificações OpenAPI; essa separação de contratos públicos não demonstra a infraestrutura interna efetivamente utilizada.[13]

## Matriz curta

“Mecânica” significa comportamento descrito no contrato público. Dependências e dificuldades são **avaliações de engenharia para uma solução própria**, não informações internas da Judit. Baixa/média/alta/muito alta indicam dificuldade relativa, sem estimar prazo ou custo.

| Função | Mecânica documentada pela Judit | Dependências de dados/acesso para uma solução própria | Dificuldade estimada |
|---|---|---|---|
| **Consulta por CNJ** | `POST /requests` com `search_type: "lawsuit_cnj"`; acompanhamento por `GET /requests/{id}` e leitura em `GET /responses`, ou webhook. Retorna dados processuais, com instâncias e anexos conforme disponibilidade/opções.[2] | Fonte autorizada para o tribunal/instância, coleta/normalização, histórico das execuções e tratamento de indisponibilidade. | Fachada **baixa**; coleta confiável **alta**. |
| **Busca CPF/CNPJ/OAB/nome** | Hot Storage síncrono em `POST /lawsuits`; histórico assíncrono em `POST /requests`; opção `search.on_demand` para busca nos tribunais. O histórico documentado entrega capa e partes, não andamentos/anexos/fase/status.[3][4] | Índice reverso documento → processos, advogados/OAB, tratamento de homônimos e proveniência. A documentação admite que muitos tribunais só publicam o nome, não o CPF/CNPJ.[3] | Consulta sobre índice pronto **média**; formar cobertura/identidade confiáveis **muito alta**. |
| **Tracking de processo conhecido** | `POST /tracking` por CNJ, recorrência configurada, atualizações por webhook; há operações de atualização, pausa e retomada.[5] | Agendador, fonte atualizada, comparação entre versões e deduplicação de movimentações/anexos. | Orquestração **média**; atualização multi-tribunal **alta**. |
| **Tracking de novas ações** | Monitoramento por documento detecta novos processos, diferente de acompanhar CNJs conhecidos. CPF/CNPJ/OAB são o foco da página; nome aparece na FAQ/enumeração. A FAQ informa que novas ações não retornam fase/status.[9][11] | Descoberta contínua de CNJs ainda desconhecidos e vínculo confiável ao documento; distinguir distribuição nova de processo antigo descoberto tardiamente. Confirmar alcance por nome antes de prometer suporte equivalente. | **Muito alta** sem base/fonte de descoberta própria. |
| **Anexos** | `attachments` lista referências; `pending` não significa arquivo baixável e `done` indica captura concluída. `with_attachments` solicita captura; o download é uma operação separada por processo/instância/anexo.[2] | Arquivos obtidos legitimamente, armazenamento e autorização por usuário/cliente; preservar formato e separar metadados de conteúdo. | Armazenamento/download **média**; captura e acesso restrito **alta**. |
| **Webhooks** | `POST` JSON para `callback_url` ou URL da conta, entregas incrementais, identificação por `callback_id` e finalização `application_info`/código `600`; documentação prevê retries.[6] | Endpoint HTTPS do cliente; para o emissor próprio, outbox/fila, tentativas, registro de entregas e idempotência. | **Média**; não depende de um datalake nacional. |
| **Cache versus atualização no tribunal** | Hot Storage lê a base, não o tribunal. No fluxo assíncrono, `cached_response: true` identifica cache e `false` nova coleta; TTL/regras de reextração podem produzir apenas cache. Existe também CNJ síncrono on-demand, condicionado a presença/idade do dado.[2][4][12] | Base materializada própria, data/proveniência da coleta, política de validade e conectores autorizados; nenhuma resposta deve ser rotulada como atualizada sem coleta correspondente. | Cache **baixa/média**; atualização e frescor confiáveis **alta**. |
| **Autenticação da API** | Header `api-key`, associado à conta/plano do fornecedor.[8] | Emitir chaves **próprias**, autorização por tenant/recurso e gestão de segredos. Chave da API não é credencial de tribunal. | **Baixa/média** para a fachada própria. |
| **Credenciais de tribunais** | Cofre referido por `customer_key`; credencial deve existir no tribunal. A Judit afirma que só acessa o permitido ao usuário; 2FA/certificado podem impor requisitos adicionais.[7] | Autorização do titular, permissão efetiva no tribunal, isolamento, revogação e cofre próprio seguro. Sem permissão, não oferecer acesso restrito. | **Alta**, com fronteira de segurança própria. |

## Distinções que mudam o projeto

1. **Fachada HTTP não é o produto de dados.** Podemos definir rotas, schemas, paginação, jobs, polling, eventos e autenticação por implementação independente. Uma OpenAPI descreve esse contrato; não fornece dados históricos, acesso aos tribunais, conectores operacionais ou direito de usar conteúdo. A página de cobertura da Judit relaciona tribunais, instâncias e sistemas: a matriz de cobertura da solução própria deve ser verificada separadamente por função, não herdada dessa lista.[10][13]
2. **Descoberta e atualização são problemas diferentes.** Consultar um CNJ informado não descobre, sozinho, todos os processos de um CPF. A própria documentação separa histórico/documento, CNJ e novas ações. Proposta: manter índice de vínculos com origem e confiança, deixando inferências explicitamente identificadas e desativadas por padrão; a Judit documenta `with_inferred_parties` como opt-in e alerta para homônimos.[3][4][11]
3. **Síncrono não significa fresco.** No CNJ síncrono on-demand, `on_demand: true` **sem TTL** dispara coleta apenas quando o processo não existe na base. A resposta desse fluxo usa `lawsuits`, enquanto Hot Storage documenta `response_data`; o on-demand síncrono não informa se houve cache ou extração. Não tratar esses formatos como intercambiáveis nem generalizar o marcador do fluxo assíncrono.[4][12]
4. **Mesmo `request_id` não significa evento duplicado.** Há entregas incrementais e versões cache/atualização; a recomendação detalhada da Judit é deduplicar por `callback_id`. Proposta: separar identidade da entrega, identidade do resultado e versão do dado, sem prometer entrega exatamente uma vez.[6]
5. **Cofre não concede permissão.** Guardar login, senha ou certificado não supera sigilo nem amplia o acesso do advogado. Proposta: limitar o escopo inicial a dados públicos com acesso e uso permitidos ou bases contratadas; habilitar conteúdo restrito somente com autorização válida e os controles correspondentes. Não contornar CAPTCHA, assinatura digital, 2FA, sigilo ou limites de acesso.[7]

**Direção recomendada — proposta, não implementação:** começar por uma cobertura explicitamente delimitada e por fontes cujo acesso/uso sejam permitidos; separar contrato HTTP, conectores de dados, normalização/índice, atualização, eventos e autorização. Só afirmar equivalência funcional em cada célula da cobertura depois de verificar dados e comportamento nessa célula. A documentação pública permite orientar essa arquitetura, não reproduzir infraestrutura privada, garantir completude nacional ou validar desempenho do fornecedor.

## Evidências e limites da pesquisa

Os trechos abaixo foram conferidos literalmente contra os textos extraídos. URLs terminadas em `.md` são as versões textuais oficiais da documentação. As especificações públicas de Requests, Tracking e Lawsuits foram acessíveis sem chave; não foram chamadas rotas de consulta ou de conta. Não houve avaliação dos fornecedores Escavador/Jusbrasil neste recorte.

## Sources

[2] https://docs.judit.io/requests/requests.md
    > "A rota de busca processual opera de forma **assíncrona**."
    > "o array é a **referência de todos os anexos do processo**, e não a lista dos arquivos que a Judit já baixou."
    > "**no máximo uma vez por dia**"
[3] https://docs.judit.io/requests/request-document.md
    > "A resposta da Consulta Histórica retorna um array paginado contendo exclusivamente a Capa e as Partes do processo (omitindo andamentos, anexos, fase e status)."
    > "Boa parte dos tribunais não publica o CPF/CNPJ das partes na capa do processo — apenas o nome."
[4] https://docs.judit.io/cache-judit/hotstorage.md
    > "Esta rota não vai ao tribunal — ela lê o datalake da Judit"
[5] https://docs.judit.io/tracking/tracking.md
    > "Você cadastra o CNJ, define a recorrência (em dias) e a Judit consulta o tribunal para você."
[6] https://docs.judit.io/webhook/callbacks.md
    > "**A entrega é incremental** — você pode receber várias respostas para o mesmo `request_id`."
    > "Use `callback_id` como chave de idempotência: rejeite duplicatas baseado nele."
[7] https://docs.judit.io/essentials/cofre-de-credenciais.md
    > "A Judit não cria usuários, senhas ou permissões dentro dos sistemas dos tribunais."
    > "Cadastrar uma credencial no Cofre não garante, por si só, acesso a processos sigilosos ou documentos restritos."
[8] https://docs.judit.io/introduction/authentication.md
    > "você deve incluir o cabeçalho `api-key`."
[9] https://docs.judit.io/resource/faq.md
    > "Não. Para isso, use a consulta CNJ (`search_type = lawsuit_cnj`)."
    > "Verifica se **novos processos** foram abertos contra o CPF/CNPJ/OAB/Nome."
[10] https://judit.io/cobertura-dos-tribunais
    > "Dados históricos + atualização em tempo real"
    > "| Tribunal | Estado | Instâncias | Sistemas | Consulta Pública |"
[11] https://docs.judit.io/tracking/tracking-document.md
    > "Diferente do monitoramento por CNJ (que vigia atualizações em um processo conhecido), aqui você descobre processos que **ainda não existiam** quando você começou a monitorar."
[12] https://docs.judit.io/cache-judit/on-demand.md
    > "A ida ao tribunal só acontece se o número do processo **não for encontrado** em nossa base de dados."
    > "Não há campo indicando se o dado veio do cache ou de uma extração nova no tribunal"
[13] https://docs.judit.io/llms.txt
    > "## Specs OpenAPI ao vivo"