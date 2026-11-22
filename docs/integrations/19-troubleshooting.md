# Troubleshooting

- **401 na API**: confira o cabeçalho `Authorization: Bearer qvk_...`, se a chave não foi revogada/vencida.
- **403 forbidden**: a chave não tem o escopo (ex.: só `ingest:read` tentando enviar).
- **Job `aguardando_ia`**: falta `OPENAI_API_KEY` no servidor; reenviar após configurar reprocessa.
- **Job `aguardando_transcricao`**: arquivo de áudio/vídeo sem transcritor instalado; instale `faster-whisper` ou envie a transcrição.
- **`sem_conteudo`**: transcrição curta demais ou ligação só com metadados.
- **“Sem responsável identificado”**: envie `employee_external_id`/`employee_name` ou associe no painel (abrir auditoria).
- **API Personalizada bloqueada**: URL interna, IP, porta diferente de 443 ou redirecionamento.
- **Credenciais não abrem após migração**: o `QUALIVIA_SECRET_KEY` (ou `data/secret.key`) mudou.
