# Telefonia: Twilio e Aircall

- Status real: **IMPLEMENTADO (beta): feito conforme a documentação oficial e coberto por testes de contrato com respostas simuladas; ainda não testado com conta real**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://www.twilio.com/docs/voice/api/recording
  - https://www.twilio.com/docs/voice/api/call-resource
  - https://developers.aircall.io/api-references
  - https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create

## Twilio
`GET https://api.twilio.com/2010-04-01/Accounts/{SID}/Recordings.json?DateCreated>=…` (paginação `next_page_uri`), dados da ligação em
`GET /Calls/{CallSid}.json`, áudio em `/Recordings/{Sid}.mp3`. Basic (Account SID ou API Key SID : token). Atendente = número `to` (recebidas) ou `from` (realizadas): associe em “Pessoas”.

## Aircall
`GET https://api.aircall.io/v1/calls?from=&order=asc&per_page=50&page=` com Basic (API ID:API Token). Limite 120 req/min. O link da gravação vale 1 hora: o download acontece na mesma execução.

## Transcrição
Gravações são transcritas pela OpenAI (`POST /v1/audio/transcriptions`, modelo `gpt-4o-mini-transcribe`, reserva `whisper-1`), em português, se a opção estiver ativa na conexão
(cobrado por minuto na conta OpenAI do servidor). O limite de 25 MB por arquivo é aplicado pelo QualivIA (não confirmado na página da OpenAI). Sem transcrição, o registro fica “Aguardando transcrição”.
A transcrição de ligação não separa quem fala; a IA avalia pelo conteúdo.

## Não implementados
Amazon Connect (use o conector S3 com as gravações), Genesys, Five9, RingCentral, 3CX, Nvoip: envie pela **API QualivIA** (`/ingestion/calls` ou `/ingestion/files`).

## Como configurar no QualivIA
Configurações › Integrações e conexões › Catálogo › **Conectar**. Preencha as credenciais, escolha o **modelo de auditoria**
(critérios + prompt da IA da sua empresa) e a frequência. “Salvar e testar” consulta a plataforma e mostra uma prévia sem
importar nada; “Importar agora” envia os registros novos para auditoria. Reimportar a mesma versão não gera auditoria duplicada.
Na 1ª importação são buscados os últimos N dias (padrão 7); depois, só o que mudou desde a última execução.
O campo **Pessoas** liga o identificador da plataforma (e-mail, ID ou telefone) ao analista do QualivIA.
