# Digisac

- Status real: **IMPLEMENTADO (beta)**: conector nativo em `connectors.py` (`digisac_fetch`), com testes de contrato; uso real confirmado pela equipe JVR com a API do Digisac.
- Data desta revisão: 2026-11-22
- Fontes: a referência oficial do Digisac não está publicada de forma legível; usadas docs.nekt.com/sources/digisac (campos, token pessoal)
  e github.com/douglara/digisac (sintaxe `where[...]`/`order`). O prefixo `/api/v1` ou `/v1` é detectado automaticamente.

## Configuração
Digisac (administrador) › Conta › API › Tokens de acesso pessoal › Gerar token. No QualivIA: Integrações › Catálogo › Digisac › Conectar.
Guia completo para o cliente: página **/docs#digisac**.

## O que o conector faz
`GET /tickets?where[isOpen]=false&where[updatedAt][$gte]=…&order[0][0]=updatedAt&order[0][1]=ASC&limit=100&page=N`,
`GET /messages?where[ticketId]=…&order[0][0]=timestamp&order[0][1]=ASC&limit=1000`, `GET /users?limit=500`.
Mensagens `type=comment` = nota interna (descartada); `type=ticket` = evento de sistema (descartado); `isFromBot` = robô; `isFromMe` = atendente.
