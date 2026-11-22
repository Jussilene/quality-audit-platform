# Tratamento de erros (API v1)

Formato: `{"error": {"code": "...", "message": "..."}}`.

| HTTP | code | Quando |
|---|---|---|
| 400 | invalid_json / invalid_payload / invalid_file / invalid_path | Corpo inválido, campo obrigatório ausente, arquivo incompatível |
| 401 | unauthorized / forbidden | Chave ausente, inválida, vencida ou revogada |
| 403 | forbidden / tenant_suspended / upload_forbidden | Sem a permissão, empresa suspensa, link de envio usado/vencido |
| 404 | not_found | Job/auditoria inexistente ou de outra empresa |
| 413 | payload_too_large | JSON acima de 10 MB (use `/ingestion/files`) |
| 429 | rate_limited | Mais de 120 requisições/minuto por chave |
| 500 | internal_error | Falha inesperada (o detalhe vai no log do job quando aplicável) |
