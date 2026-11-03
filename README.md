# API Jurídica Própria

Repositório privado para desenvolver uma API jurídica independente, orientada à carteira autorizada de um escritório, com proveniência, histórico e integrações homologadas por fonte.

**Estado inicial: pesquisa e desenho técnico.** A API HTTP, os workers e as integrações de produção ainda não estão implementados neste repositório. Os endpoints descritos são propostas, não serviços disponíveis. Não há cron, deploy ou consulta automática a pessoas/processos.

## Objetivo

Construir consultas por CNJ, atualização assíncrona, histórico, eventos e reconciliação com o Astrea, separando o contrato HTTP da obtenção legítima dos dados. Busca por documento e descoberta de novos processos dependem de fontes e vínculos comprovados; não prometemos cobertura nacional nem equivalência integral com fornecedores.

Judit, Escavador e Jusbrasil são referências de funcionalidades documentadas, não fontes de código proprietário a copiar.

## Comece por aqui

1. [Arquitetura proposta](docs/arquitetura.md)
2. [Roadmap e critérios de aceite](docs/roadmap.md)
3. [Comparativo dos fornecedores](docs/pesquisa/comparativo-fornecedores.md)
4. [Judit: contratos e semântica](docs/pesquisa/judit.md)
5. [Fontes oficiais CNJ e limites de uso](docs/pesquisa/fontes-oficiais.md)
6. [Auditoria estática do coletor anterior](docs/pesquisa/codigo-arquitetura.md)
7. [Segurança e privacidade](SECURITY.md)

## Primeiro incremento proposto

- Corrigir promoção indevida de identidade, falha tratada como vazio e paginação incompleta.
- Definir modelos de processo/instância, observação, evidência, cobertura e job.
- Implementar leitura por CNJ e pedidos explícitos de atualização, com testes offline.
- Homologar cada fonte separadamente, mediante acesso e uso autorizados.

## Regras de qualidade

- Resultado vazio não é prova de inexistência de processo.
- Nome semelhante não confirma documento nem vínculo processual.
- Cache, momento da coleta e atualização na origem são informações distintas.
- Não fundir instâncias ou fontes diferentes apenas porque compartilham um CNJ.
- Sem exportação atual e escopo conhecido do Astrea, a conferência é **NÃO VERIFICADO**.
- Documentação pública ou teste com mock não comprova integração em produção.

## Continuar em outra máquina

Com GitHub CLI autenticado em uma conta com acesso ao repositório:

```bash
gh repo clone silviopontesdemiranda13-oss/api-juridica-propria
cd api-juridica-propria
```

Este checkout contém documentação e planejamento. Não exporta sessões do Hermes, bancos locais, cookies, credenciais ou dados do escritório. O código legado não foi importado neste commit; sua auditoria foi preservada para orientar uma migração seletiva e revisada.

## Escopo do primeiro commit

Inclui os pareceres da pesquisa anterior, fontes com pequenos trechos de evidência, arquitetura, roadmap e regras de segurança. Não inclui planilhas, autos, bases de clientes, dumps de páginas de terceiros, ambiente virtual nem arquivos de configuração de contas. Consulte a [proveniência dos documentos](docs/pesquisa/README.md).

Nenhuma licença de código aberto foi aplicada. Os direitos e termos dos fornecedores e das fontes permanecem independentes da visibilidade privada deste repositório.
