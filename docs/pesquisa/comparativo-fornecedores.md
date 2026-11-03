# APIs jurídicas próprias — Judit, Escavador e Jusbrasil

## Escopo e estado

Análise de documentação pública para orientar uma implementação independente de funcionalidades. Não é cópia do código dos fornecedores, benchmark de cobertura nem validação de produção. Não foram consumidas APIs de consulta sobre pessoas/processos, usadas credenciais, ativados monitoramentos ou criados recursos de nuvem. O usuário confirmou os três fornecedores e autorizou considerar outras fontes pertinentes.

## Conclusão técnica

É viável construir uma API própria que consulte os dados aos quais o escritório tem acesso autorizado, normalize resultados, mantenha histórico e entregue eventos. Não é responsável prometer equivalência nacional apenas por reproduzir rotas HTTP: obter dados completos, atualizados e corretamente vinculados às partes é outro problema.

A documentação da Judit distingue consultas assíncronas (`requests`), monitoramento (`tracking`) e leitura síncrona do datalake (`lawsuits`).[1] Portanto, uma interface semelhante precisa separar consulta ao que já se tem em base da atualização na fonte; isso não significa que conhecemos a implementação interna do fornecedor.

## Funcionalidades observadas nas fontes

| Fornecedor | O que a documentação evidencia | Limite relevante |
|---|---|---|
| Judit | Consulta por CNJ e por documento, base histórica, atualização sob demanda, monitoramento e callbacks.[1] | A FAQ condiciona o acesso a processos em segredo de justiça ao fornecimento de credenciais do advogado; não é acesso público irrestrito.[2] |
| Escavador | Busca de envolvidos por nome ou CPF/CNPJ, monitoramento com frequência e opções de documentos.[3][5] | A documentação distingue documentos públicos de autos completos; os autos requerem credenciais.[4] |
| Jusbrasil Soluções | Consulta estruturada, base histórica e busca sob demanda nos tribunais.[7] | A consulta CPF/CNPJ documentada exclui processos que estavam sob segredo de justiça quando os robôs os consultaram.[8] |

O Jusbrasil publica documentação de integração destinada a desenvolvedores terceiros.[6]

A API comercial do Jusbrasil não equivale ao site inteiro: a página oficial informa que ela não disponibiliza jurisprudência nem Jus IA.[7]

Há uma diferença de produto importante dentro do próprio Jusbrasil: no serviço de **distribuições**, a documentação diz que a filtragem é baseada no nome da parte e que a cobertura não é integral.[9] Isso não autoriza generalizar esse comportamento para todos os seus endpoints nem tratar busca por nome como identificação inequívoca por CPF.

## O que podemos implementar por conta própria

Esta classificação é avaliação de engenharia, não promessa de prazo ou cobertura.

| Função desejada | Implementação proposta | Principal condição |
|---|---|---|
| Consultar CNJ conhecido | Validar formato/DV, consultar conectores autorizados e devolver registros separados por tribunal/grau/instância | Fonte acessível e matriz de cobertura verificada |
| Consultar dados já coletados | Banco próprio, índices e cache com data real de coleta | Não confundir cache recente com dados atualizados na origem |
| Atualizar um processo | Job assíncrono, estado consultável e resultado por fonte | Conector funcionando e permissão de acesso |
| Detectar novos andamentos | Comparar observações normalizadas e gerar eventos idempotentes | Cobertura da fonte e tratamento de correções/duplicatas |
| Enviar webhooks | Fila de saída, assinatura, identificador de evento, confirmação e reenvio limitado | Destino autorizado; impedir SSRF e não incluir segredos ou dados desnecessários |
| Buscar por CPF/CNPJ | Índice de vínculos documento↔processo sustentados por evidência | Ter obtido legitimamente o identificador e o vínculo; não inferi-los só pelo nome |
| Buscar por nome/OAB | Pesquisa com candidatos, evidências e revisão de homônimos | Resultado por nome não prova identidade nem cobertura nacional |
| Descobrir novos processos | Ingestão das distribuições permitidas + confronto com uma carteira autorizada | Mais difícil que acompanhar uma lista de CNJs conhecida |
| Baixar documentos | Conectores que respeitam permissões, armazenamento privado e auditoria | Nem todo documento é público ou disponível à credencial utilizada |
| Resumir documentos | Camada opcional de IA com citações por página/trecho | Só sobre documentos efetivamente obtidos; IA não preenche lacunas da coleta |
| Conferir Astrea | Comparação por CNJ contra exportação atual ou integração documentada e autorizada | Cadastro no Astrea é evidência separada da existência do processo no tribunal |

## Arquitetura sugerida

```text
Planilha / carteira autorizada / sistema do escritório
                     ↓
               API própria
                     ↓
     autorização + validação + pedido idempotente
                     ↓
        fila de consultas e conectores por fonte
                     ↓
    dados brutos privados + normalização versionada
                     ↓
     banco pesquisável + evidências de cada vínculo
                     ↓
       comparação de versões + fila de eventos
                     ↓
        relatório / webhook / conferência Astrea
```

Sugestão de contrato próprio, não endpoints já implementados:

- `POST /v1/consultas`: solicita consulta e retorna um identificador de job.
- `GET /v1/consultas/{id}`: informa andamento, erros, cobertura e resultado.
- `GET /v1/processos/{cnj}`: lê o que já existe na base, com proveniência e instâncias.
- `POST /v1/processos/{cnj}/atualizacoes`: solicita atualização na fonte.
- `POST /v1/monitoramentos`: apenas após autorização expressa para a carteira e a periodicidade.
- `POST /v1/conferencias/astrea`: compara arquivos/entradas autorizadas, sem cadastrar ou alterar processos.

Eu começaria com Python e uma camada HTTP pequena, reaproveitando o coletor validado depois de revisar seus contratos. Banco e fila devem seguir a escala real: não há justificativa demonstrada para introduzir Kubernetes, um índice de busca distribuído ou vários microsserviços já no protótipo. Em ambiente concorrente, avaliar PostgreSQL; em execução local pequena, avaliar a adequação de SQLite em vez de migrar por hábito.

## Qualidade que precisa existir desde o início

- Armazenar fonte, identificador original, momento de coleta e, separadamente, data de atualização declarada pela fonte.
- Distinguir `não localizado nesta fonte`, `acesso negado`, `indisponível`, `parcial` e `completo no escopo observado`.
- Nunca converter falha de rede/autenticação em uma lista vazia de processos.
- Não usar um CNJ sozinho para fundir registros de instâncias diferentes; preservar relações entre numerações quando a fonte as fornece.
- Preservar identificadores literais; rejeitar números inválidos em vez de repará-los por inferência.
- Exibir a cobertura pesquisada e a data da pesquisa, não uma alegação de completude nacional.
- Testar limites de paginação, exclusões, atrasos, repetição de jobs, eventos duplicados, correções de andamentos e ausência de identificação das partes.
- Separar dados de clientes e permissões; definir finalidade, retenção, auditoria e revisão dos termos/licenças das fontes.
- Respeitar controles de acesso e limites documentados. Não usar bypass de CAPTCHA, sigilo, assinatura ou bloqueio como estratégia de coleta.

## Caminho recomendado

1. Definir a carteira e os tribunais prioritários antes de prometer amplitude nacional.
2. Expor consulta por CNJ, proveniência e exportação de resultados sobre fontes que já possam ser validadas.
3. Acrescentar atualização assíncrona e histórico; só depois autorizar monitoramento e callbacks.
4. Construir busca por documento à medida que houver vínculos identificados com evidência suficiente.
5. Avaliar uma alternativa **híbrida**: infraestrutura própria para o fluxo comum e fornecedor contratado apenas para lacunas autorizadas. É uma opção de arquitetura, não contratação ou pressuposto de redução de custo.
6. Medir acerto, cobertura por fonte, defasagem, falhas e custo operacional em uma amostra autorizada antes de comparar com os fornecedores.

Reproduzir o software pode reduzir dependência, mas os custos se deslocam para coleta, armazenamento, manutenção, segurança e operação. Sem medições de volume e fontes prioritárias, não há estimativa confiável de economia, prazo ou custo mensal.

## Fontes oficiais: alternativa condicionada, não substituto universal

**DataJud:** o glossário público documenta metadados, classes/assuntos, órgãos, graus e movimentos; não é um catálogo de todas as peças e identidades das partes.[12]

A Portaria CNJ 374/2026 passou a prever polos ativo/passivo de pessoas jurídicas e remessa diária, com prazo de adequação. A previsão normativa não comprova que os campos já estejam expostos na API: o glossário consultado ainda não os documenta. Não foi testado mapping nem busca por CNPJ em produção.[10][12]

**Bloqueador de uso:** a redação atual determina fins legais, **não comerciais e autorizados** e veda modificação, distribuição, venda ou exploração comercial dos dados.[10] Não é responsável pressupor que uso interno de escritório esteja automaticamente liberado ou construir uma API comercial revendendo essa base sem resolver o enquadramento e as autorizações. A norma também ressalva a precisão, integridade e atualidade das remessas.[11]

**DJEN:** é fonte de publicações de atos judiciais; a resolução distingue, por exemplo, dispositivo de sentença e ementa de acórdão. Uma publicação não equivale ao conjunto completo de documentos dos autos.[15]

**Jus.br/PDPJ:** o portal oferece consultas nos sistemas conectados e funcionalidades conforme o perfil do usuário. Isso não concede automaticamente a uma aplicação privada autorização de integração ou uma API nacional irrestrita.[13]

O relatório `fontes-oficiais.md` detalha ainda as buscas oficiais documentadas por CPF/CNPJ e seus regimes de acesso. É incorreto generalizar a ausência de campos no glossário do DataJud para dizer que nenhuma fonte oficial possui busca por documento. Esse relatório distingue obrigação normativa, contrato publicado, elegibilidade e implementação efetivamente testada.

## Reaproveitamento do coletor e correções prioritárias

A inspeção estática confirmou uma base CLI com conectores e comparadores, não uma API HTTP própria em produção. Antes de expor o coletor, as seguintes falhas verificadas no código precisam de regressões e correção:

1. **Identidade:** uma PJ importada da BrasilAPI é armazenada como `confirmado`, e `match` promove esse estado a `DOCUMENTO_TRIBUNAL` sem exigir prova do documento nos autos (`indice_partes.py:90–108,135–149`). Nome/razão social não devem virar identidade processual confirmada por esse atalho.
2. **Falhas versus vazio:** `buscar_por_nomes` captura `DjenError`, imprime aviso e retorna os achados acumulados, sem estado estruturado de falha/parcialidade (`buscar_documento.py:132–147`). Uma API não pode perder essa distinção.
3. **Completude:** `datajud.por_cnj` usa limite padrão `size=5` e não verifica total/paginação antes de devolver a lista (`datajud.py:101–107`); o comentário “todos os graus” não é garantia de completude.

O parecer `codigo-arquitetura.md` acrescenta observações sobre histórico, associações, comparador Astrea legado e escritor da planilha. A suíte anterior terminou com **126 aprovados em 2,98 s, saída 0**; isso não elimina lacunas de semântica nem demonstra integrações reais.

## Reproduzir comportamento exige mais que nomes de endpoints

Uma diferença concreta da documentação detalhada da Judit: no CNJ síncrono, `on_demand: true` sem TTL só dispara coleta se o processo não existir na base; esse fluxo não informa se a resposta veio do cache ou de nova extração.[14] Portanto, não tratar a expressão “on-demand” como garantia uniforme de frescor nem aplicar as regras de um endpoint aos demais.

Se for necessária compatibilidade com um consumidor já existente, a proposta é criar um adaptador de contratos documentados — schemas, estados, paginação e semântica de erros — sobre nosso núcleo. Essa compatibilidade não pode declarar fontes, cobertura, permissões ou atualização que a solução própria não possui.

## Verificação concluída e entregáveis

Três frentes foram concluídas: contrato público Judit, fontes oficiais CNJ e inspeção estática do código. Os arquivos foram lidos na consolidação, os achados centrais de código conferidos e os atos/glossário relevantes recuperados novamente da origem oficial. A validação de citações comprova correspondência entre referências e trechos; não transforma documentação comercial em benchmark nem norma em implantação certificada.

- `judit.md`: funções, cache, callbacks, anexos e credenciais.
- `fontes-oficiais.md`: DataJud, DJEN, Jus.br/PDPJ, acesso e limites de uso.
- `codigo-arquitetura.md`: componentes reutilizáveis, riscos e sequência técnica.

O próximo passo recomendado é um MVP interno por CNJs conhecidos e fontes cujo uso seja autorizado, precedido das correções semânticas acima. A descoberta nacional por CPF/CNPJ e a substituição integral de fornecedores ficam como etapas posteriores, condicionadas a dados, acesso, licença e cobertura demonstrados. Nenhuma API própria, integração de produção ou rotina de monitoramento foi implementada nesta análise.

## Sources

[1] https://docs.judit.io/introduction/introduction
[2] https://docs.judit.io/resource/faq
[3] https://api.escavador.com/v2/docs/consulta-de-processos-de-envolvidos — Consulta De Processos De Envolvidos - Escavador Business API - Documentação
[4] https://api.escavador.com/v2/docs/atualizacao-de-processos — Atualizacao De Processos - Escavador Business API - Documentação
[5] https://api.escavador.com/v2/docs/monitoramento-de-processos — Monitoramento De Processos - Escavador Business API - Documentação
[6] https://api.jusbrasil.com.br/docs/index.html — Documentação de integração via API
[7] https://conteudo.jusbrasil.com.br/api — APIs Jusbrasil Soluções: Dados Processuais em Tempo Real para Automação Jurídica
[8] https://api.jusbrasil.com.br/docs/consulta_processual_por_cpf_cnpj/index.html — Consulta processual por CPF/CNPJ | Documentação de integração via API
[9] https://api.jusbrasil.com.br/docs/distribuicao/duvidas_distribs.html — Dúvidas | Documentação de integração via API
[10] https://atos.cnj.jus.br/atos/detalhar/6972 — https://atos.cnj.jus.br/atos/detalhar/6972
[11] https://atos.cnj.jus.br/atos/detalhar/3453 — https://atos.cnj.jus.br/atos/detalhar/3453
[12] https://datajud-wiki.cnj.jus.br/api-publica/glossario — Glossário de Dados | Datajud-Wiki
[13] https://docs.pdpj.jus.br/servicos-negociais/portal-servicos/introducao — Introdução | Documentação PDPJ-Br
[14] https://docs.judit.io/cache-judit/on-demand.md — https://docs.judit.io/cache-judit/on-demand.md
[15] https://atos.cnj.jus.br/atos/detalhar/4509 — https://atos.cnj.jus.br/atos/detalhar/4509
