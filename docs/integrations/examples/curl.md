# Exemplos cURL (substitua SEU-DOMINIO e SUA_CHAVE)

```bash
# Testar a chave
curl https://SEU-DOMINIO/api/v1/integrations/status -H "Authorization: Bearer SUA_CHAVE"

# Enviar atendimento
curl -X POST https://SEU-DOMINIO/api/v1/ingestion/conversations \
  -H "Authorization: Bearer SUA_CHAVE" -H "Content-Type: application/json" \
  -d '{"external_id":"atendimento-123","type":"chat","employee_external_id":"func-10","employee_name":"Carla",
       "started_at":"2026-11-22T09:00:00-03:00","ended_at":"2026-11-22T09:15:00-03:00",
       "messages":[{"sender_type":"customer","timestamp":"2026-11-22T09:00:00-03:00","text":"Preciso de ajuda"},
                   {"sender_type":"employee","timestamp":"2026-11-22T09:00:18-03:00","text":"Olá! Vou verificar."}]}'

# Consultar o job e a auditoria
curl https://SEU-DOMINIO/api/v1/ingestion/jobs/JOB_ID -H "Authorization: Bearer SUA_CHAVE"
curl https://SEU-DOMINIO/api/v1/audits/MEETING_ID -H "Authorization: Bearer SUA_CHAVE"

# Enviar arquivo (2 passos)
curl -X POST https://SEU-DOMINIO/api/v1/ingestion/files -H "Authorization: Bearer SUA_CHAVE" -H "Content-Type: application/json" \
  -d '{"filename":"reuniao.vtt","size":'$(stat -c%s reuniao.vtt)',"type":"meeting","external_id":"reuniao-55","employee_name":"Ana"}'
curl -X PUT "https://SEU-DOMINIO/UPLOAD_URL_RECEBIDA" --data-binary @reuniao.vtt -H "Content-Type: application/octet-stream"
```
