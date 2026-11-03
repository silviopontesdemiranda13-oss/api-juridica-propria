# Segurança e privacidade

O repositório deve permanecer privado. Não adicionar colaboradores, torná-lo público ou distribuir seu conteúdo sem autorização do responsável.

## Não versionar

- Credenciais, API keys, tokens, cookies, sessões de navegador e códigos de autenticação.
- Chaves privadas, certificados e seus PINs/senhas.
- Planilhas/exportações de clientes, autos, documentos e bases processuais.
- SQLite, dumps, logs de produção, gravações ou histórico do Hermes.
- Arquivos `.env`, configurações de contas e diretórios de cofre.

A `.gitignore` é uma barreira auxiliar, não detector de segredos. Revisar sempre `git diff --cached` e a lista de arquivos antes de cada commit. Fixtures futuras devem ser sintéticas e não derivadas de dados identificáveis de clientes.

## Integrações

A autorização para criar este repositório não habilita coleta, monitoramento ou uso de credenciais. Cada fonte requer validação de acesso, finalidade, termos e escopo. Não contornar CAPTCHA, sigilo, 2FA, assinatura ou controles de acesso. Não abrir comunicações com possíveis efeitos processuais para testar conectividade.

Separar credenciais da API própria, credenciais dos fornecedores e credenciais dos tribunais. Preferir mecanismos de segredo apropriados ao ambiente e evitar valores em URLs, argumentos, logs e respostas HTTP.

## Relato de vulnerabilidades

Comunicar de forma privada ao responsável pelo repositório. Não anexar segredos nem dados de clientes a issues, mesmo privadas. Se houver exposição de credencial, interromper o uso e coordenar revogação/rotação; apagar o arquivo não remove cópias do histórico Git.

## Estado inicial

Este commit contém documentação, não um serviço em execução. Nenhum certificado, token de integração ou dado de cliente é necessário para ler os documentos.
