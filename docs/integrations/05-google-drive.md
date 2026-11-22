# Google Drive

- Data desta revisão: 2026-11-22 · Status real: **PRONTO** (implementação já em uso no sistema).
- Referência usada no código: Google Drive API v3 — https://developers.google.com/workspace/drive/api/reference/rest/v3
  (link registrado no projeto; conteúdo não reverificado nesta revisão).
- Autenticação: OAuth 2.0 com PKCE e `state` (cliente OAuth tipo Desktop do QualivIA) ou conta de serviço.
- Escopo usado: `https://www.googleapis.com/auth/drive` (necessário para a cópia opcional para a pasta de supervisores;
  apenas leitura bastaria sem essa cópia — oportunidade de reduzir o escopo).
- Recursos usados no código: `files.list` (pastas e arquivos), `files.get` com `alt=media` (download),
  `files.export` para Google Docs em texto, `files.copy` (cópia opcional), `changes.getStartPageToken` e `changes.list`
  (detecção de novidades). Pastas compartilhadas e atalhos são suportados.
- Webhooks (push notifications): não usados; o sistema consulta alterações periodicamente.
- Limitações: o download baixa os vídeos para o servidor (atenção ao espaço em disco).
- Como configurar: Configurações › Google Drive › Conectar com Google › informar a pasta principal.
