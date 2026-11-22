# Chat e atendimento: Zendesk, Freshdesk, Intercom e HubSpot

- Status real: **IMPLEMENTADO (beta): feito conforme a documentação oficial e coberto por testes de contrato com respostas simuladas; ainda não testado com conta real**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://developer.zendesk.com/api-reference/ticketing/ticket-management/incremental_exports/
  - https://developer.zendesk.com/api-reference/ticketing/tickets/ticket_comments/
  - https://developer.zendesk.com/api-reference/ticketing/users/users/
  - https://developers.freshdesk.com/api/
  - https://developers.intercom.com/docs/references/rest-api/api.intercom.io/conversations/searchconversations
  - https://developers.intercom.com/docs/references/rest-api/api.intercom.io/conversations/retrieveconversation
  - https://developers.hubspot.com/docs/api-reference/conversations-conversations-v3/threads/get-conversations-v3-conversations-threads

## Zendesk
`GET https://{subdomínio}.zendesk.com/api/v2/incremental/tickets/cursor` (start_time na 1ª vez, depois cursor), comentários
`GET /api/v2/tickets/{id}/comments`, pessoas `GET /api/v2/users/show_many?ids=` (perfil end-user = cliente; agent/admin = atendente).
Autenticação Basic `{e-mail}/token:{token}`. Exportação incremental: só administradores, 10 requisições/min. Comentário não público = nota interna (descartada).

## Freshdesk
`GET https://{domínio}.freshdesk.com/api/v2/tickets?updated_since=&per_page=100&page=`, `GET /tickets/{id}/conversations`, `GET /agents/{id}`.
Basic `chave:X`. `incoming` = cliente; `private` = nota (descartada). Status 4/5 = resolvido/fechado.

## Intercom
`POST https://api.intercom.io/conversations/search` (updated_at > última execução) e `GET /conversations/{id}?per_page=500`.
Bearer. Autor `admin/team` = atendente, `user/lead/contact` = cliente, `bot` = robô; `note` = nota interna. Cabeçalho `Intercom-Version` não enviado (usa a versão do app) — não verificado.

## HubSpot (Conversations Inbox)
`GET https://api.hubspot.com/conversations/v3/conversations/threads` e `/threads/{id}/messages`. Token de app privado com `conversations.read`.
Remetente `A-` = usuário HubSpot (atendente), `V-` = visitante (cliente); `COMMENT` = comentário interno (descartado).
Filtro por data feito no QualivIA pelo campo `latestMessageTimestamp` da conversa (não verificado como filtro da API).

## Não implementados (documentação oficial não verificada)
Digisac, Movidesk (documentação inacessível), Blip (API de histórico não confirmada), Zenvia, Huggy, Octadesk.
Use a **API Personalizada** (se a plataforma tiver API REST de histórico) ou a **API QualivIA**.

## Como configurar no QualivIA
Configurações › Integrações e conexões › Catálogo › **Conectar**. Preencha as credenciais, escolha o **modelo de auditoria**
(critérios + prompt da IA da sua empresa) e a frequência. “Salvar e testar” consulta a plataforma e mostra uma prévia sem
importar nada; “Importar agora” envia os registros novos para auditoria. Reimportar a mesma versão não gera auditoria duplicada.
Na 1ª importação são buscados os últimos N dias (padrão 7); depois, só o que mudou desde a última execução.
O campo **Pessoas** liga o identificador da plataforma (e-mail, ID ou telefone) ao analista do QualivIA.
