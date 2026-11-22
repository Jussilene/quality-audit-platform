# Google Meet

- Data desta revisão: 2026-11-22
- **Status real: PARCIAL.** O QualivIA audita reuniões do Meet a partir dos **arquivos que o Meet salva no Google Drive**
  (gravação `.mp4` e transcrição/“Anotações do Gemini” em Google Docs), pareados pelo horário de início.
- **Google Meet REST API** (registros de conferência, transcrições, participantes): **não integrada; documentação não verificada nesta fase.**
- Pré-requisitos (do lado do cliente): gravação e/ou transcrição habilitadas na conta Google Workspace (dependem do plano
  Workspace — não verificado aqui) e arquivos salvos na pasta configurada no QualivIA.
- Sem transcrição e sem transcritor local, a reunião fica em “Aguardando transcrição”. Nada é inventado.
- Como testar: grave uma reunião curta com transcrição ativa, aguarde o arquivo no Drive e clique em “Sincronizar agora”.
