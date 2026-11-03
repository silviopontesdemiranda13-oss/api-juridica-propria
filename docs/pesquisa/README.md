# Pesquisa e proveniência

Este diretório preserva os pareceres produzidos na pesquisa documental anterior. Eles foram copiados sem alterações de conteúdo; os hashes constam em `manifesto-documentos.json`.

- `comparativo-fornecedores.md`: síntese Judit, Escavador, Jusbrasil e fontes oficiais.
- `judit.md`: contratos públicos, cache, atualização, anexos e callbacks.
- `fontes-oficiais.md`: análise CNJ, DataJud, DJEN, Jus.br/PDPJ e condições de uso.
- `codigo-arquitetura.md`: inspeção estática do coletor anterior, não importado neste commit.

As referências arquivo:linha da auditoria são relativas à versão local indicada no próprio parecer. Sem o código correspondente, não são referências executáveis neste checkout. Resultados de testes mencionados são históricos e não representam execução de testes neste repositório.

## Fontes

Cada parecer mantém sua própria numeração de citações. Os ledgers JSON incluem somente as fontes citadas no respectivo parecer, preservando os IDs originais, URLs, datas e pequenos trechos verificados:

| Parecer | Ledger |
|---|---|
| Comparativo | `fontes.json` |
| Judit | `judit-fontes.json` |
| Fontes oficiais | `fontes-oficiais-ledger.json` |

No ledger do comparativo, o trecho da fonte 3 termina antes do CNPJ de exemplo presente na documentação: foi mantido somente um prefixo literal suficiente para evidenciar o parâmetro. Não foi inserido identificador substituto.

Capturas integrais de páginas, PDFs oficiais, scripts auxiliares e diretórios de evidências mencionados nos pareceres **não foram publicados neste repositório**. Os URLs e trechos permitem conferir as referências; a captura histórica completa permanece no workspace de pesquisa original. Documentação de fornecedor não é benchmark, e previsão normativa não comprova implementação em produção.

Este material não inclui processos, pessoas pesquisadas, planilhas do escritório ou credenciais. A permissão de acesso/uso às fontes ainda precisa ser validada antes de implementar coleta produtiva.
