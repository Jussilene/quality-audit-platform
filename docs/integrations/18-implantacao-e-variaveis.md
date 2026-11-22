# Implantação e variáveis de ambiente

| Variável | Uso |
|---|---|
| `OPENAI_API_KEY` | Auditoria por IA |
| `QUALIVIA_SECRET_KEY` | Chave Fernet para criptografar credenciais de integrações (obrigatória em produção) |
| `HOST`, `PORT`, `TRUST_PROXY`, `COOKIE_SECURE` | Servidor e proxy HTTPS |
| `SYNC_INTERVAL_MINUTES`, `CHANGES_POLL_SECONDS` | Sincronização |
| `MIN_TRANSCRIPT_CHARS` | Tamanho mínimo para auditar |
| `WHISPER_MODEL` | Modelo do transcritor local (se instalado) |
| `OWNER_EMAIL`, `OWNER_PASSWORD` | Conta do dono (1ª execução) |

Produção: publicar atrás de proxy com HTTPS, informar a URL pública aos clientes da API, fazer backup de `data/` e do
`QUALIVIA_SECRET_KEY` (sem ele as credenciais salvas não podem ser lidas).
