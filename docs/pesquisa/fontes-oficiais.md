# Backend jurídico próprio: fontes oficiais CNJ, possibilidades e limites

**Verificação documental:** 03/11/2026 (UTC). **Contexto:** uso próprio de escritório, com autorização para os casos acompanhados. **Escopo:** documentação pública do CNJ/PDPJ, atos normativos consolidados, manuais e contrato Swagger publicado pelo CNJ. Não foram consultados processos, pessoas, CPF/CNPJ ou comunicações reais; não foram chamados endpoints de pesquisa judicial, nem usados tokens, contas ou credenciais. Não houve coleta de pessoas, agendamento, provisionamento cloud ou bypass. O único endereço `api.swaggerhub.com` acessado entrega um documento de especificação, não resultados de consultas judiciais.

## 1. Conclusão executiva

- **É viável construir a camada de backend e substituir parte das funções de um agregador**, sobretudo consulta de metadados/capa, classificação TPU, movimentos e organização de publicações.[1][18][25]
Isso não demonstra substituição integral da cobertura, dos documentos e da descoberta de processos por identidade oferecidos por um fornecedor comercial.[1][18][25]
- **A frase “DataJud não tem partes” precisa de correção temporal e de escopo.** O glossário público consultado não documenta campos de partes/CPF/CNPJ; porém a **Portaria CNJ 374/2026**, publicada em 19/08/2026, alterou a Portaria 160/2020 para prever, no mínimo, **“polo ativo e polo passivo, quando pessoas jurídicas”** na API pública e ferramentas do DataJud.[18][44][21]
A norma e o glossário não estão alinhados nesse ponto; não foi verificado se essa ampliação já está implantada nem seu nome de campo.[18][44][21]
- **É incorreto afirmar que nenhuma fonte oficial busca CPF/CNPJ.** A Resolução 121/2010 prevê pesquisa por cadastro de contribuinte nas consultas públicas dos tribunais, com exceções; o manual oficial do Jus.br documenta busca autenticada por CPF/CNPJ da parte; e a PDPJ possui serviços de identidade com acesso restrito.[45][30][33]
Existência oficial não equivale a uma API anônima nacional liberada a qualquer backend privado.[45][30][33]
- **DJEN/Comunica é fonte de publicações, não cópia integral dos autos.** Pode fornecer texto publicado, nomes e advogados/OAB, sem assegurar cadastro completo de partes, CPF/CNPJ estruturados, todas as peças ou toda a movimentação do processo.[25][50]
- **A licença de uso é um bloqueador independente da engenharia.** A norma atual do DataJud e o termo disponibilizado pelo CNJ restringem fins comerciais e exploração/distribuição dos dados.[44][22]
Uso interno por escritório não deve ser presumido automaticamente “não comercial”; o enquadramento precisa de validação antes de produção ou substituição de fornecedor.[44][22]

**Leitura correta da viabilidade:** implementar endpoints próprios é diferente de possuir dados completos, atuais, licenciados e acessíveis em todo o país. Esta análise confirma documentação e limites; não mede disponibilidade operacional nem promete equivalência com Judit, Escavador ou Jusbrasil, fornecedores confirmados pelo usuário. A comparação comercial documental está em `comparativo-fornecedores.md`.

## 2. Não confundir os objetos

| Objeto | O que representa | Limite relevante |
|---|---|---|
| Cadastro/capa processual | Número CNJ, tribunal, instância, classe, assuntos, órgão, datas e sistema | “Capa” não significa automaticamente cadastro completo de partes, valor da causa ou contatos. O contrato deve indicar cada campo.[18][30] |
| Movimentos | Eventos processuais, códigos/descrições TPU e datas; eventualmente complementos | Descrição do movimento não é a peça nem o inteiro teor da decisão que o originou.[18] |
| Publicação DJEN | Ato publicado/intimação/edital, texto e destinatários informados | Não contém necessariamente todas as ocorrências e documentos dos autos.[25][50] |
| Documento/peça | Arquivo ou conteúdo integral de uma decisão, petição, prova etc. | Há distinção entre decisões de livre acesso, outros documentos sujeitos a identificação e autos sigilosos.[45] |
| Identidade da parte | Associação entre pessoa, nome, CPF/CNPJ, polo e processo | Campo de pesquisa por CPF, retorno de CPF e cadastro de identidade verificado são capacidades diferentes; uma não comprova as outras.[30][45][50] |

## 3. DataJud: base interna, projeção pública e mudança em 2026

### 3.1 A base nacional não se confunde com a API pública

A Resolução 331/2020, art. 3º, estabelece alimentação com processos físicos ou eletrônicos, públicos ou sigilosos; o art. 6º inclui preenchimento de dados das partes.[11]
Já o art. 11 delega ao ato da Presidência quais informações serão disponibilizadas pela API pública, resguardados sigilo e confidencialidade.[11]
Portanto, presença de dados no MTD/base interna não prova exposição pública dos mesmos campos.[11]

O acesso ampliado previsto no parágrafo único do art. 11 depende de requerimento de **ente público ou instituição de pesquisa** e termo específico com cláusulas de sigilo.[11]
Isso não é uma autorização automática para escritório privado receber a base interna.[11]

### 3.2 O que o glossário público efetivamente documenta

O esquema publicado lista os seguintes grupos de atributos; esta é descrição do documento, não amostra obtida em consulta real:[18]

| Grupo | Atributos documentados |
|---|---|
| Identificação | `id`, `tribunal`, `numeroProcesso`, `grau` |
| Capa | `dataAjuizamento`, `nivelSigilo`, `formato.codigo/nome`, `sistema.codigo/nome` |
| Classificação | `classe.codigo/nome`, `assuntos[].codigo/nome` |
| Órgão | `orgaoJulgador.codigo/nome/codigoMunicipioIBGE` |
| Movimentos | `movimentos[].codigo/nome/dataHora` |
| Complementos tabelados | `movimentos[].complementosTabelados[].codigo/descricao/valor/nome` |
| Órgão do movimento | `movimentos[].orgaoJulgador.codigoOrgao/nomeOrgao` |
| Controle de atualização | `dataHoraUltimaAtualizacao`, `@timestamp` |

**Ausências no glossário consultado:** não há atributos documentados de nome/CPF/CNPJ das partes, relação estruturada de advogados/OAB, arquivo/URL de todas as peças, conteúdo integral dos autos, contatos ou valor da causa.[18]
A conclusão demonstrável é **“não documentado nesse glossário público”**, não “inexistente em toda a base DataJud ou em qualquer fonte oficial”.[18][11]

O `id` é definido pela chave `Tribunal_Classe_Grau_OrgaoJulgador_NumeroProcesso`.[18]
Como recomendação de modelagem, preservar a origem/instância e não tratar cegamente o número CNJ como identificador de uma única linha de retorno.[18]

### 3.3 Atualização normativa que impede uma conclusão antiga sobre partes

A Portaria 374/2026 está identificada como vigente no cadastro oficial e sua redação está incorporada à Portaria 160/2020 consolidada.[44][21]
Na nova redação do art. 3º, consta:[44][21]

> “XI – polo ativo e polo passivo, quando pessoas jurídicas.”[44]

Também há previsão de prioridade processual, enquanto o glossário consultado não apresenta um campo de prioridade.[44][18]
Para segredo de justiça, a nova redação determina exclusão **ou anonimização** dos dados — não é correto repetir apenas a redação antiga de exclusão absoluta como se fosse a regra atual.[44][18]

| Questão | Evidência disponível | Conclusão permitida |
|---|---|---|
| Polos de pessoas jurídicas | Previstos expressamente na norma de 2026; ausentes no glossário consultado | Ampliação normativa confirmada; implantação e contrato técnico não confirmados.[44][18] |
| Nome de campo de CNPJ e busca por CNPJ na API pública DataJud | Não especificados no inciso citado nem no glossário | Não inventar `partes.cnpj`, mapping, payload ou rota; a previsão de polo PJ não comprova pesquisa operacional por CNPJ.[44][18] |
| Partes pessoas físicas e CPF na projeção pública DataJud | Não aparecem no glossário; o inciso novo se limita a pessoas jurídicas | Não prometer índice público nacional de CPF por essa fonte, tampouco generalizar a conclusão a outras fontes oficiais.[18][44] |
| Todos os documentos | Não documentados pelo glossário da API pública | Não tratar essa API como repositório de peças.[18] |

### 3.4 Cobertura e atualidade

A documentação possui aliases por tribunal, abrangendo segmentos estadual, federal, trabalhista, eleitoral, militar e tribunais superiores relacionados.[20]
A listagem consultada não inclui um alias do STF; não se deve vender cobertura do STF como comprovada por ela.[20]

A carga inicial mínima da Resolução 331, art. 3º, § 1º, na redação vigente, compreende processos em tramitação e baixados a partir de **1º/01/2020**.[11]
Isso é piso normativo, não garantia de acervo histórico completo anterior, nem prova de que cada registro esperado foi recebido e publicado.[11]

**Não repetir “atualização mensal” como regra atual sem ressalva:** a Portaria 374/2026 passou a determinar remessa diária e concedeu **180 dias desde a publicação** para adequações tecnológicas dos tribunais.[44]
Em 03/11/2026, esse período de adequação ainda está em curso.[44]
Remessa diária ao CNJ não equivale a SLA de atualização instantânea da API pública.[44]

A norma consolidada afirma que os dados refletem as remessas dos tribunais e que o CNJ não garante precisão, integridade ou atualidade.[21]
O glossário diferencia `movimentos.dataHora`, `dataHoraUltimaAtualizacao` (origem/`millisInsercao`) e `@timestamp` (atualização do documento no índice); esses horários não são intercambiáveis.[21][18]

### 3.5 Acesso, limites e licença

- A documentação descreve autenticação por **chave pública** do DPJ/CNJ, que pode ser alterada.[5]
Nenhuma chave foi usada nesta pesquisa; o valor não é reproduzido no relatório.
- As rotas documentadas são organizadas por tribunal e a API aceita buscas/agregações no padrão Elasticsearch.[20][52]
Isso facilita um adaptador técnico, mas não cria campos que não estejam expostos.[20][52]
- A wiki aponta atualmente para o **Termo v1.2, de 27/11/2023**; não adotar a versão 1.1 que ainda aparece em mecanismos de busca como se fosse a referência atual.[19][22]
- O item 3.13 da v1.2 prevê **até 120 requisições por minuto**, salvo autorização expressa escrita; o 3.14 permite reduzir limites sem aviso.[22]
Isso não é promessa de capacidade, disponibilidade ou SLA.[22]
- O item 3.11 diz literalmente que o usuário concorda em não usar a API para coletar informações pessoais de terceiros; os itens 4.1–4.6 tratam de LGPD, segurança, cruzamentos e compartilhamento.[22]
A finalidade profissional e eventual autorização do cliente não devem ser usadas para ignorar as condições específicas da fonte.[22]
- A Portaria 160 consolidada, art. 4º, §§ 2º–3º, mantém fins legais, **não comerciais e autorizados**, e veda modificação, distribuição, venda ou exploração comercial dos dados.[44][21]
O § 5º exige citar CNJ e DataJud como fontes.[44]
Qualquer projeto produtivo precisa resolver esse enquadramento, inclusive se for apenas interno.[44][21]

## 4. DJEN/Comunica: publicação oficial, não inventário completo do processo

### 4.1 Conteúdo e finalidade

A Resolução 455/2022 consolidada, arts. 11–14, disciplina o DJEN.[25]
O art. 12, § 1º, exige na intimação tribunal, órgão, número único do processo, nomes das partes, advogados e números OAB; o § 2º preserva as regras de sigilo.[25]
O art. 13 abrange despachos, decisões interlocutórias, **dispositivo das sentenças**, **ementa dos acórdãos**, intimações não pessoais, distribuições e editais, entre outros atos previstos.[25]

Assim, uma publicação pode conter texto juridicamente útil e nomes, mas **dispositivo/ementa não significam necessariamente inteiro teor da sentença/acórdão**.[25]
Também não representam todas as petições, provas, anexos e eventos existentes no sistema de tramitação.[25]

### 4.2 Contrato de API encontrado em documentação oficial

A página CNJ “Orientações aos Tribunais” aponta para a especificação `cnj/pcp/1.0.0` no SwaggerHub.[23]
A interface HTML desse vínculo retornou 404 nesta verificação, mas o documento Swagger correspondente foi obtido em **https://api.swaggerhub.com/apis/cnj/pcp/1.0.0**, com título `PCP`, versão `1.0.0` e host de homologação `hcomunicaapi.cnj.jus.br`.[50]
É um contrato publicado e vinculado pelo CNJ, não documentação de fornecedor privado.[23][50]

**Caminhos descritos, não executados:**[50]

- `GET /api/v1/comunicacao` — “Método de consulta de comunicações”.[50]
- `GET /api/v1/comunicacao/{hash}/certidao` — rota de certidão, não download genérico de todos os autos.[50]

No `GET /api/v1/comunicacao`, os parâmetros de query documentados são `numeroOab`, `ufOab`, `nomeAdvogado`, `nomeParte`, `numeroProcesso`, `dataDisponibilizacaoInicio` e `dataDisponibilizacaoFim`.[50]
**Não há parâmetro CPF/CNPJ nessa operação da versão obtida**; isso não é prova de inexistência em outras APIs oficiais ou versões.[50]

O schema de resposta documenta, entre outros: `id`, `data_disponibilizacao`, `siglaTribunal`, `tipoComunicacao`, `nomeOrgao`, `texto`, `numero_processo`, `meio`, `link`, `tipoDocumento`, `nomeClasse`, `codigoClasse`, `numeroComunicacao`, `ativo`, `hash`; `destinatarios[].nome/polo`; e `destinatarioadvogados[].advogado.nome/numero_oab/uf_oab`. São nomes/destinatários da comunicação, não certificação de que todos os sujeitos, documentos de identidade e polos do processo estejam completos.[50]

**Autenticação precisa ser descrita por operação:** o contrato obtido não declara `security` no GET de consulta, enquanto inclusão/remoção declaram Bearer.[50]
A orientação CNJ exige usuário com permissão no Corporativo para a integração de publicação pelos tribunais.[23]
Não extrapolar essa exigência para afirmar que toda leitura exige login, nem extrapolar a ausência de `security` no documento para garantir leitura anônima irrestrita e estável em produção.[50][23]

**Limite de atualidade do contrato:** a página de integração faz referência à Resolução 234/2016 e a uma “primeira versão”; a regra vigente consultada é a Resolução 455 consolidada. Não se demonstrou que a especificação 1.0.0 esteja sincronizada com a implementação atual. Paginação, quotas, limites de janela, SLA, novos filtros e histórico integral em produção **não foram certificados**.[23][25][50]

### 4.3 O que isso permite e o que não permite concluir

- É base documental para um conector de publicações por processo/OAB/nome e data, sujeito à confirmação do contrato operacional e das condições aplicáveis; não para presumir que uma ocorrência por nome identifica inequivocamente uma pessoa.[50]
- O `link` é descrito como “Link para o inteiro teor da comunicação”: não comprova acesso universal a peças ou documentos dos autos.[50]
- CPF/CNPJ não são campos obrigatórios do art. 12, § 1º, nem aparecem como atributos de destinatário no contrato examinado. Eventual documento citado no texto de uma publicação não transforma a fonte em cadastro confiável de identidade.[25][50]
- A orientação técnica explica que a publicação é passiva: o sistema de origem informa a data de disponibilização. Não se inferem completude retrospectiva, chegada de todo movimento ou cobertura histórica igual entre tribunais.[23]
- A Resolução 455, art. 27, não alcança o STF, embora admita integração voluntária. “Nacional” não deve ser usado como prova de que todos os acervos, épocas e sistemas estejam integralmente presentes.[25]

## 5. CPF/CNPJ, documentos e PDPJ: fontes oficiais existem, mas com regimes distintos

### 5.1 Consultas públicas dos tribunais — Resolução 121/2010

A redação consolidada consultada inclui a alteração pela Resolução 700/2026. O art. 4º trata das consultas públicas dos **sistemas de tramitação e acompanhamento dos tribunais e conselhos**, não de um suposto endpoint único nacional do DataJud. Seu inciso III prevê:[45]

> “III – número de cadastro das partes no cadastro de contribuintes do Ministério da Fazenda;”[45]

Os demais critérios incluem número do processo, nomes das partes, nomes dos advogados e OAB.[45]
Há restrições expressas no § 1º: nos casos criminais ali definidos, consulta por número; na Justiça do Trabalho, pelos critérios dos incisos I, IV e V.[45]
Os nomes das vítimas não integram os dados básicos dos processos criminais.[45]
Não é correto usar esse dispositivo para prometer pesquisa pública indiscriminada de trabalhadores ou de histórico criminal.[45]

O art. 2º inclui entre dados de livre acesso nomes, movimentos e **inteiro teor das decisões, sentenças, votos e acórdãos**, fora das exceções de sigilo.[45]
O art. 3º diferencia o acesso a todo o processo por partes/advogados habilitados e a possibilidade de acesso por profissionais cadastrados não vinculados, com demonstração/registro de interesse e ressalvas.[45]
Isso refuta tanto “nenhum documento oficial é público” quanto “toda peça dos autos é anônima e livremente baixável”.[45]

**Limite:** regra de consulta em portal não demonstra implementação uniforme, API aberta, permissão para coleta em massa nem licença de redistribuição.[45]

### 5.2 Jus.br — busca por identidade documentada, após autenticação

O **Manual do usuário do Jus.br, atualizado em 12/11/2025**, seção “Consultar processos”, pp. 15–21, afirma a necessidade de autenticação e mostra as opções **CPF da Parte**, **CNPJ da Parte**, OAB, número do processo e pesquisa de STF por classe/número. Também descreve resultados com processo, datas, classe, assunto, partes e órgão, além das abas de documentos e movimentos.[30]

Esse é um contraexemplo oficial direto à tese de que não existe busca processual oficial por CPF/CNPJ. O manual também documenta perfis e variação de serviços conforme o usuário. A introdução técnica delimita a consulta aos sistemas conectados à PDPJ; não comprova que um sistema privado possa usar essas funções por service account ou que todos os documentos sejam expostos a qualquer perfil.[30][46]

### 5.3 Cabeçalho Processual — capacidade documentada, contrato atual não confirmado

As notas oficiais da versão 1.1.0, de 27/07/2022, registram “Consultar processo por CPF”, “Consultar processo por CNPJ”, consulta por OAB e movimentos por número.[26]
A mesma versão registra a retirada da lista de movimentos do retorno por OAB e CPF/CNPJ.[26]
Versões posteriores registram validação de acesso, ocultação de partes trabalhistas e regras de sigilo.[26]

Essas notas são evidência de capacidade oficial, **não autorização de uso anônimo**. A página principal do serviço retornou 404 na verificação, e as notas acessíveis chegam à versão 1.5.1, de 22/02/2023; isso não estabelece qual versão está hoje em produção. Há ainda nota de descontinuação de `/api/v1/processos findByParametros`. Não gerar cliente atual a partir de uma rota antiga ou inventar o sucessor.[26]

### 5.4 Identidade não é sinônimo de acesso processual público

- **Pessoas/PDPJ:** a documentação descreve armazenamento centralizado de pessoas físicas, jurídicas e entes despersonalizados, documentos preferencialmente CPF, vínculos, endereços e enriquecimento com bases autoritativas. É serviço estruturante do ecossistema; sua descrição não concede a um escritório acesso irrestrito aos cadastros.[16]
- **Consulta Nacional de Pessoas (CNP):** o manual descreve busca por CPF/CNPJ e processos vinculados, mas diz expressamente que **apenas magistrados** podem acessar o serviço.[33]
Não é alternativa disponível por padrão a um escritório de advocacia.[33]
- **Gestão de Clientes (GeCli):** o FAQ oficial menciona “Consulta CPF” como exemplo no catálogo e documenta análise/aprovação, termos e credenciais para integrações. A referência prova a existência de governança para APIs de identidade, mas não define ali o contrato dessa API nem prova que ela devolva processos ou que o escritório seja elegível.[15]
- **SSO:** a documentação exige cliente cadastrado para a integração. Login humano no Jus.br, credencial de integração e autorização de determinada API são pré-requisitos distintos; documentação pública não os substitui.[47][15]

### 5.5 Domicílio Judicial Eletrônico não é o DJEN

O DJEN publica atos; o Domicílio centraliza citações e comunicações que exigem ciência/intimação pessoal, com identificação por CPF/CNPJ.[25]
A Resolução 455, arts. 18–20, diferencia os regimes.[25]
**Acessar o conteúdo da comunicação, inclusive por API, pode aperfeiçoar a comunicação e produzir efeitos de prazo**; não é uma operação a automatizar como mero teste de leitura.[25]

A documentação da PDPJ prevê consulta às comunicações destinadas à própria instituição e acesso de representados conforme o vínculo/representação, além de integração institucional. A geração de credenciais descrita está disponível para CNPJs de órgãos públicos e empresas privadas; não se deve extrapolar essa regra para qualquer conta PF ou para mensagens de terceiros.[13]

Nos detalhes de integração, há token, `tenantId`, auditoria `On-behalf-Of` e filtros por datas/processo. O CPF de `On-behalf-Of` identifica o usuário responsável pela operação, **não é filtro de busca de qualquer pessoa**. A documentação limita a listagem a uma janela de até **7 dias** com início/fim ou a número de processo. O art. 22 da Resolução 455 prevê disponibilidade das comunicações por **24 meses**, com possibilidade de exclusão posterior — não um arquivo eterno dos autos.[13][25]

## 6. O que pode substituir de agregadores comerciais

A tabela expressa conclusão de engenharia a partir das fontes, não comparação testada de planos comerciais. Não foram auditados contratos nem chamadas de Judit ou dos outros fornecedores.

| Função pretendida | Substituição com fontes oficiais | Condição/parte que continua faltando |
|---|---|---|
| Capa/metadados por número conhecido | **Viável em escopo delimitado** com DataJud | Qualidade das remessas, diferenças de instância/origem, lacunas históricas e enquadramento de uso.[18][20][21] |
| Linha do tempo de movimentos | **Viável, sem promessa de tempo real/completude** | Registrar origem e atualização; a norma de remessa diária não é SLA ponta a ponta.[18][44] |
| Publicações/intimações do DJEN | **Parcialmente viável** | Contrato operacional/limites a confirmar; publicação não cobre toda comunicação pessoal ou todo movimento.[25][50] |
| Alertas, cache, normalização e interface própria | **Camada de aplicação tecnicamente implementável** | Essa camada não cria dados ausentes, direitos de acesso ou autorização comercial; DataJud exige resolver restrições.[22][44] |
| Descobrir processos por CPF/CNPJ | **Existe em fontes oficiais, mas não confirmado como API pública irrestrita para este backend** | Portal autenticado, regras locais, perfis e aprovação; CNP restrita a magistrados; polos PJ do DataJud previstos sem mapping confirmado.[30][33][44] |
| Índice nacional de nomes/partes e identidade | **Não demonstrado como substituição completa** | Publicações fornecem nomes parciais/contextuais; CPF de terceiro e dados cadastrais têm regime próprio. Não fazer resolução de homônimos por suposição.[45][50][22] |
| Todas as peças/PDFs e autos sigilosos | **Não pela API pública DataJud + DJEN isoladamente** | Acesso a documentos depende da fonte, do perfil e do processo; a publicidade de decisões não torna todas as peças livres.[18][25][45] |
| Receber comunicações pessoais dos clientes | **Possível apenas dentro do acesso/representação e integração autorizados** | Domicílio não é fonte pública de mensagens alheias; abertura pode gerar ciência.[13][25] |
| Mesma cobertura nacional/histórica, latência e SLA do fornecedor | **Não comprovado** | É necessário medir cobertura autorizadamente e contratar/validar níveis de serviço; as próprias fontes não garantem completude/atualidade.[21][25] |

**Consequência prática:** pode-se reduzir dependência de um agregador para uma carteira conhecida e funções delimitadas. Não há base documental para prometer clone integral nem percentual de equivalência. Esta frente de fontes oficiais não auditou contratos comerciais nem executou benchmarks dos fornecedores; a comparação funcional documental deve ser lida com essa limitação.

## 7. Recomendações para o projeto Python — não implementadas nesta tarefa

Estas são recomendações derivadas da análise, não alegações de alterações nos módulos:

1. **`datajud.py`:** trocar afirmações universais de ausência de partes por algo como: “o glossário público consultado não documenta partes/CPF/CNPJ; a norma de 2026 prevê polos de pessoas jurídicas, com implantação/mapping ainda não verificados”. Não adicionar campos presumidos.[18][44]
2. **`djen.py`:** separar publicação de movimento/capa/documento e armazenar a referência oficial; tratar a especificação 1.0.0 como evidência contratual publicada, não como contrato atual validado em produção.[25][50]
3. **`indice_partes.py`:** representar separadamente nome observado, pessoa identificada e vínculo confirmado; um nome em destinatário de publicação não comprova CPF nem lista completa das partes.[50]
4. **`store.py`/`fluxo.py`:** recomendar registros de procedência, instante do evento, instante de atualização na origem quando disponível, instante de ingestão local, versão do contrato, escopo autorizado e estado de completude. `@timestamp` do índice não deve ser apresentado como última movimentação.[18]
5. **`tribunais.py`:** usar catálogo versionado de aliases oficiais, preservando tokens exatamente como publicados. Não incluir STF por suposição nem corrigir silenciosamente grafias de aliases; confirmar documentalmente mudanças antes de utilizá-las.[20]
6. **Integrações PDPJ:** modelar capacidades por fonte/perfil; manter os módulos dependentes de autorização desativados até existir aprovação aplicável. Não reutilizar identidade de usuário, tenant ou escopo de outra instituição.[13][15][47]
7. **Ausência de resultado:** distinguir “não localizado nesta fonte/escopo”, “fonte indisponível”, “não autorizado”, “sigiloso/anonimizado” e “sem informação”. Nenhuma dessas condições, isoladamente, equivale a certidão negativa ou prova de inexistência de processo.
8. **Governança:** validar termos da fonte antes de ingestão produtiva, delimitar a carteira autorizada e a finalidade, minimizar identidade persistida e impedir acesso/distribuição fora do escopo. Não tratar consentimento como dispensa automática das condições de uso.[22][44]

## 8. Limites da verificação e pontos pendentes

**Verificado:** textos oficiais atuais recuperados, o glossário público efetivamente publicado, manuais e especificação Swagger; trechos do apêndice foram conferidos literalmente contra os arquivos de evidência locais. As alterações de 2026 foram lidas no ato modificador e/ou no texto consolidado, não deduzidas de comentários do código.

**Não verificado por decisão de escopo:** respostas reais das APIs, existência de qualquer processo/pessoa, mapping de polos PJ em produção, latência, disponibilidade, elegibilidade do escritório a serviços PDPJ, cobertura por tribunal/ano, funcionamento atual de filtros, paginação, quotas DJEN, permissões de download de documentos e direito contratual de uso comercial. Não foram criadas contas nem solicitadas autorizações.

**Problemas documentais observados:**

- `https://comunica.pje.jus.br/` não foi extraído por timeout. Isso é falha de recuperação da página nesta pesquisa, não prova de indisponibilidade do serviço.
- `https://docs.pdpj.jus.br/servicos-estruturantes/cabecalho-processual/` retornou HTTP 404; as notas oficiais e o manual Jus.br foram usados com seus limites de data, sem inventar substituto.
- A UI `https://app.swaggerhub.com/apis-docs/cnj/pcp/1.0.0` retornou 404, mas a especificação pública correspondente foi recuperada. Nenhuma operação de consulta descrita nela foi chamada.
- O manual Jus.br inicialmente falhou no extrator remoto; o PDF oficial foi obtido diretamente e seu texto foi extraído. Não se usou cópia de terceiro para preencher a lacuna.

Os arquivos auxiliares em `evidencias-oficiais/` registram documentos, trechos e status; `capturas.json` contém URLs e horários das capturas principais. Valores de chave pública não foram reproduzidos no relatório. Nenhum arquivo do backend jurídico foi alterado.

**Síntese final:** a arquitetura de uma API própria é reproduzível; uma base nacional completa, identificada por CPF/CNPJ, atual e com todos os documentos não nasce da soma DataJud público + DJEN. As fontes oficiais são mais capazes do que a tese “nenhuma busca CPF”, mas mais condicionadas do que a tese “tudo é aberto e substitui qualquer agregador”.[18][25][30]
## Sources

[1] https://datajud-wiki.cnj.jus.br/api-publica — DataJud — apresentação da API pública
    > "A API Pública do Datajud é uma ferramenta que permite o acesso público aos metadados de processos judiciais de todo o Brasil."
    > "Através dessa API, desenvolvedores e pesquisadores têm acesso a informações de capas processuais e movimentações relacionadas aos processos judiciais de todas as instâncias do Judiciário brasileiro."
[5] https://datajud-wiki.cnj.jus.br/api-publica/acesso — DataJud — acesso e chave pública (valor suprimido)
    > "A autenticação da API Pública do Datajud é realizada através de uma Chave Pública, gerada e disponibilizada pelo DPJ/CNJ."
    > "a chave poderá ser alterada pelo CNJ a qualquer momento."
[11] https://atos.cnj.jus.br/atos/detalhar/3428 — Resolução CNJ 331/2020 — texto consolidado
    > "O DataJud será alimentado com dados e metadados processuais relativos a todos os processos físicos ou eletrônicos, públicos ou sigilosos, de qualquer das classes previstas nas Tabelas Processuais Unificadas"
    > "A carga inicial do DataJud conterá, no mínimo, os processos que estejam em tramitação no Poder Judiciário e os que tenham sido baixados a partir de 1º de janeiro de 2020."
    > "O fornecimento de dados além do estabelecido no ato da Presidência dependerá de requerimento do ente público ou instituição de pesquisa interessada e de termo específico a ser firmado com o CNJ, que conterá cláusula de sigilo e confidencialidade."
[13] https://docs.pdpj.jus.br/servicos-negociais/domicilio-judicial-eletronico — Domicílio Judicial Eletrônico | Documentação PDPJ-Br
    > "As APIs do Domicílio estão destinadas ao público-alvo do sistema e possibilitam às instituições que já possui sistemas internos de monitoramento das suas comunicações processuais integrar-se ao Domicílio Judicial Eletrônico e consumir os expedientes destinados a elas."
    > "A funcionalidade "Gerenciar credenciais API" estará disponível somente para CNPJs de órgãos públicos e empresas privadas."
    > "Observação: Para obter resultado na consulta será necessário enviar dataInicio com a dataFim, seguindo um intervalor de 7 dias no máximo ou o numeroProcesso."
[15] https://docs.pdpj.jus.br/assets/files/FAQ_GeCli-b07331c9fd2a0ae8f48fdb1170e44bd7.pdf — PDPJ — FAQ do Gestão de Clientes (GeCli)
    > "Usuários externos (PF/PJ): representantes de órgãos do ecossistema de Justiça e instituições parceiras, mediante cadastro, análise e aprovação conforme as políticas do CNJ."
    > "por exemplo, Consulta CPF, Consulta IES, PJe Gateway"
    > "O Catálogo de APIs é o módulo público do sistema que exibe todas as APIs disponíveis para integração no ecossistema da PDPJ."
[16] https://docs.pdpj.jus.br/servicos-estruturantes/pessoas — PDPJ — serviço estruturante Pessoas
    > "O objetivo do serviço de cadastro de pessoas é armazenar de forma centralizada os dados de todas as pessoas (físicas, jurídicas e entes despersonalizados) utilizados pelos demais serviços e módulos da PDPJ, bem como pelos diversos sistemas de processo judicial eletrônico."
    > "Buscar os dados de outras bases autoritativas, como o da Receita Federal, SIEEL (endereços eleitorais), etc.;"
[18] https://datajud-wiki.cnj.jus.br/api-publica/glossario — DataJud — glossário do esquema público
    > "id | text/keyword | Identificador da origem do processo no Datajud - Chave Tribunal_Classe_Grau_OrgaoJulgador_NumeroProcesso"
    > "movimentos.dataHora | datetime | Data e hora da ocorrência de movimentação"
    > "dataHoraUltimaAtualizacao | datetime | Milisegundos do atributo millisInsercao da origem do dado"
    > "@timestamp | datetime | Timestamp da atualização do documento no índice"
[19] https://datajud-wiki.cnj.jus.br/api-publica/termo-uso — DataJud — página de termos com vínculo à versão 1.2
    > "3.6. O CNJ não garante a precisão, integridade ou atualidade dos dados fornecidos pela API;"
[20] https://datajud-wiki.cnj.jus.br/api-publica/endpoints — DataJud — relação oficial de tribunais e aliases
    > "A API Pública do Datajud oferece várias rotas para pesquisa de informações processuais devido à natureza e organização do Judiciário brasileiro."
[21] https://atos.cnj.jus.br/atos/detalhar/3453 — Portaria CNJ 160/2020 — consolidação com alterações até 374/2026
    > "XI – polo ativo e polo passivo, quando pessoas jurídicas."
    > "Os dados fornecidos pela API refletem as remessas realizadas pelos respectivos tribunais de origem, não cabendo ao Conselho Nacional de Justiça a responsabilidade por garantir sua precisão, integridade ou atualidade."
[22] https://formularios.cnj.jus.br/wp-content/uploads/2023/11/Termos-de-uso-api-publica-V1.2.pdf — DataJud — Termo de Uso v1.2, 27/11/2023
    > "3.3. A API é fornecida exclusivamente para fins legais, não comerciais e autorizados, sendo seu uso indevido, abusivo, ilegal, malicioso ou imoral estritamente proibido."
    > "3.11. O usuário concorda em não usar a API para coletar informações pessoais de terceiros."
    > "3.13. O usuário concorda em não realizar mais de 120 requisições por minuto, a menos que tenha autorização expressa por escrito do CNJ."
    > "3.17. O usuário concorda em não tentar contornar as medidas de segurança ou autenticação implementadas pela API."
[23] https://www.cnj.jus.br/programas-e-acoes/processo-judicial-eletronico-pje/comunicacoes-processuais/orientacoes-aos-tribunais — CNJ — DJEN e orientações de integração para tribunais
    > "As publicações ocorrem por intermédio de APIs (Application Programming Interface) que fornecem operações de autenticação, envio e consulta de comunicações, bem como emissão de certidões de recebimento no formato PDF."
    > "Para autenticação na API, é necessária a disponibilização de usuário e senha no sistema de controle de acesso do CNJ (Corporativo) com permissão de acesso à plataforma."
    > "As publicações ocorrem de modo passivo, ou seja, cabe ao sistema de origem da publicação informar a data de sua disponibilização no DEJN."
[25] https://atos.cnj.jus.br/atos/detalhar/4509 — Resolução CNJ 455/2022 — consolidada com 569/2024 e 624/2025
    > "Na intimação realizada pelo DJEN deverá constar, obrigatoriamente, sob pena de nulidade, a indicação do tribunal, do órgão julgador, o número único do processo, os nomes das partes, de seus advogados e os respectivos números de inscrição na OAB"
    > "O Domicílio Judicial Eletrônico será utilizado exclusivamente para citação por meio eletrônico e comunicações processuais que exijam vista, ciência ou intimação pessoal da parte ou de terceiros, com exceção da citação por edital, a ser realizada via DJEN."
    > "O aperfeiçoamento da comunicação processual por meio eletrônico, com a correspondente abertura de prazo, se houver, ocorrerá no momento em que o destinatário, por meio do Portal de Serviços, ou por integração automatizada via consumo de API, obtiver acesso ao conteúdo da comunicação."
    > "As normas previstas nesta Resolução não alcançam o Supremo Tribunal Federal que, todavia, poderá integrar-se ao Portal de Serviços, ao DJEN e ao Domicílio Eletrônico."
[26] https://docs.pdpj.jus.br/servicos-estruturantes/release-notes/cabecalho-processual — Notas da versão do Cabeçalho Processual
    > "Consultar processo por CPF"
    > "Consultar processo por CNPJ"
    > "Retirar a lista de movimentos do retorno na consulta por OAB e CPF/CNPJ"
    > "Descontinuar endpoint /api/v1/processos findByParametros"
    > "Ocultar dados das partes em processo trabalhista"
[30] https://docs.pdpj.jus.br/assets/files/Manual_Jusbr-1f633a7a5628a18da9aef7066e3b6dd3.pdf — docs.pdpj.jus.br › assets › filesManual do usuário
    > "Para consultar um determinado processo, o(a) usuário(a) deve estar autenticado na plataforma do Portal de Serviços."
    > "CPF da Parte;"
    > "CNPJ da Parte;"
    > "lista todos os documentos juntados no processo."
    > "A quantidade e os tipos de serviços disponíveis variam de acordo com o perfil do usuário."
[33] https://docs.pdpj.jus.br/servicos-negociais/cnp/manual_usuario_cnp — manual_usuario_cnp | Documentação PDPJ-Br
    > "O acesso ao sistema se dá por meio do Portal Jus.br (www.jus.br) e apesar de diferentes usuários poderem acessar o Portal apenas Magistrados poderão ter acesso a Consulta Nacional de Pessoas."
    > "CPF ou CNPJ;"
    > "Buscas por CPF/CNPJ devem ser feitas usando números de CPF/CNPJ válidos, do contrário um erro é exibido abaixo do campo CPF/CNPJ e o botão de Buscar não é habilitado."
[44] https://atos.cnj.jus.br/atos/detalhar/6972 — Portaria CNJ 374/2026 — altera a Portaria 160/2020
    > "XI – polo ativo e polo passivo, quando pessoas jurídicas."
    > "Os dados do DataJud serão encaminhados ao CNJ de forma diária."
    > "Fica concedido o prazo de 180 (cento e oitenta) dias, contados da publicação desta Portaria, para que os tribunais promovam as adequações tecnológicas necessárias para garantir a remessa diária dos dados."
    > "Os processos que tramitam em segredo de justiça terão seus dados excluídos ou anonimizados."
    > "É vedada a modificação, distribuição, venda ou qualquer tipo de exploração comercial dos dados disponibilizados."
[45] https://atos.cnj.jus.br/atos/detalhar/92 — Resolução CNJ 121/2010 — consolidada, inclusive 700/2026
    > "III – número de cadastro das partes no cadastro de contribuintes do Ministério da Fazenda;"
    > "II - aos incisos I, IV e V da cabeça deste artigo, nos processo sujeitos à apreciação da Justiça do Trabalho."
    > "IV – inteiro teor das decisões, sentenças, votos e acórdãos."
    > "Os nomes das vítimas não se incluem nos dados básicos dos processos criminais."
[46] https://docs.pdpj.jus.br/servicos-negociais/portal-servicos/introducao — PDPJ — introdução e escopo do Portal Jus.br
    > "A visualização das funcionalidades e serviços é personalizada, de acordo com o perfil do usuário, como advogados(as), magistrados(as), servidores(as) do Poder Judiciário e cidadãos e cidadãs."
    > "Consultar Processo: consulta unificada a todos os processos eletrônicos em andamento nos sistemas de tramitação processual conectados à PDPJ-Br;"
[47] https://docs.pdpj.jus.br/servicos-estruturantes/autenticacao-sso — PDPJ — autenticação SSO e cliente de integração
    > "Antes de mais nada, o seu sistema, módulo ou serviço deve possuir um cliente cadastrado junto ao SSO, em nome de quem serão expedidos access tokens para os usuários do seu sistema/módulo/serviço."
[50] https://api.swaggerhub.com/apis/cnj/pcp/1.0.0 — CNJ/PCP — contrato Swagger 2.0, versão 1.0.0 (somente documento)
    > ""description": "Método de consulta de comunicações""
    > ""description": "Teor da Comunicação""
    > ""in": "query", "name": "nomeParte", "type": "string""
    > ""in": "query", "name": "numeroProcesso", "type": "string""
    > ""numero_oab": { "type": "string""
    > ""host": "hcomunicaapi.cnj.jus.br", "schemes": [ "https""
[52] https://datajud-wiki.cnj.jus.br/api-publica/consideracoes_finais
    > "A API Pública do Datajud suporta parâmetros de buscas e agregações no padrão do Elasticsearch, tornando a busca de dados mais eficiente e precisa."
