# Armazenamento: OneDrive/SharePoint, Dropbox, Amazon S3 e Google Cloud Storage

- Status real: **IMPLEMENTADO (beta): feito conforme a documentação oficial e coberto por testes de contrato com respostas simuladas; ainda não testado com conta real**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://learn.microsoft.com/en-us/graph/api/driveitem-list-children?view=graph-rest-1.0
  - https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0
  - https://docs.dropboxapi.com/dropbox-api/docs/get-started/authorization
  - https://docs.dropboxapi.com/dropbox-api/api-reference/user-endpoints/files/list-folder.md
  - https://docs.dropboxapi.com/dropbox-api/api-reference/user-endpoints/files/download.md
  - https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html
  - https://docs.cloud.google.com/storage/docs/interoperability

## Organização das pastas
`Pasta escolhida/Nome do analista/arquivo`. Arquivos aceitos: transcrições `.vtt .srt .txt .docx .pdf` e áudio/vídeo
`.mp3 .m4a .wav .mp4 .webm .ogg .flac` (até 25 MB para a transcrição pela OpenAI; maiores ficam “Aguardando transcrição”).

## OneDrive / SharePoint (Microsoft Graph)
- `GET /v1.0/drives/{drive}/root:/{pasta}:/children`, `.../items/{id}/children`, download `.../items/{id}/content` (redireciona para link pré-autenticado).
- Permissão de aplicativo mínima: `Files.Read.All`. Informe o ID do drive (SharePoint) ou o e-mail do dono do OneDrive (`GET /users/{e-mail}/drive`).

## Dropbox
- App no App Console com `files.metadata.read` e `files.content.read`. O QualivIA gera o link de autorização com `token_access_type=offline`;
  o código é trocado por refresh token (`POST https://api.dropboxapi.com/oauth2/token`).
- `POST /2/files/list_folder` (recursivo) + `/2/files/list_folder/continue`; download `POST https://content.dropboxapi.com/2/files/download` com `Dropbox-API-Arg`.

## Amazon S3 / Google Cloud Storage
- `GET /?list-type=2&prefix=&continuation-token=` e `GET /{chave}` com assinatura AWS Signature V4 (validada com o vetor de exemplo oficial da AWS nos testes).
- Credencial só com `s3:ListBucket` e `s3:GetObject`. Gravações do **Amazon Connect** salvas no S3 entram por aqui.
- Google Cloud Storage via chaves HMAC em `storage.googleapis.com`: região `auto` e `list-type=2` **não verificados** na documentação.

## Como configurar no QualivIA
Configurações › Integrações e conexões › Catálogo › **Conectar**. Preencha as credenciais, escolha o **modelo de auditoria**
(critérios + prompt da IA da sua empresa) e a frequência. “Salvar e testar” consulta a plataforma e mostra uma prévia sem
importar nada; “Importar agora” envia os registros novos para auditoria. Reimportar a mesma versão não gera auditoria duplicada.
Na 1ª importação são buscados os últimos N dias (padrão 7); depois, só o que mudou desde a última execução.
O campo **Pessoas** liga o identificador da plataforma (e-mail, ID ou telefone) ao analista do QualivIA.
