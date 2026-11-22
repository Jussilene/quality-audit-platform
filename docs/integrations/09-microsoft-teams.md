# Microsoft Teams

- Status real: **IMPLEMENTADO (beta): feito conforme a documentação oficial e coberto por testes de contrato com respostas simuladas; ainda não testado com conta real**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow
  - https://learn.microsoft.com/en-us/graph/api/onlinemeeting-getallTranscripts?view=graph-rest-1.0
  - https://learn.microsoft.com/en-us/graph/api/calltranscript-get?view=graph-rest-1.0

## O que o conector faz
1. Token de aplicativo (client credentials): `POST https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token`, escopo `https://graph.microsoft.com/.default`.
2. Para cada organizador: `GET /v1.0/users/{id}/onlineMeetings/getAllTranscripts(meetingOrganizerUserId='{id}',startDateTime=…)` com paginação `@odata.nextLink`.
3. Conteúdo: `GET /v1.0/users/{id}/onlineMeetings/{meetingId}/transcripts/{transcriptId}/content?$format=text/vtt` (com nomes de quem falou).
   Se o locatário bloquear a atribuição de falantes (403), usa `Accept: application/vnd.microsoft.graph.transcript+text` (sem nomes).

## Permissões (administrador do Microsoft 365)
- Permissão de **aplicativo** `OnlineMeetingTranscript.Read.All` (+ `User.Read.All` se informar e-mails) com consentimento do administrador.
- **Política de acesso de aplicativo** (application access policy) do Teams concedida aos organizadores.
- Reuniões de canal não são cobertas por esse endpoint.

## Como configurar no QualivIA
Configurações › Integrações e conexões › Catálogo › **Conectar**. Preencha as credenciais, escolha o **modelo de auditoria**
(critérios + prompt da IA da sua empresa) e a frequência. “Salvar e testar” consulta a plataforma e mostra uma prévia sem
importar nada; “Importar agora” envia os registros novos para auditoria. Reimportar a mesma versão não gera auditoria duplicada.
Na 1ª importação são buscados os últimos N dias (padrão 7); depois, só o que mudou desde a última execução.
O campo **Pessoas** liga o identificador da plataforma (e-mail, ID ou telefone) ao analista do QualivIA.
