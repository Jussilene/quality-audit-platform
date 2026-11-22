# Catálogo de conectores — status real

| Conector | Categoria | Status | Observação |
|---|---|---|---|
| QualivIA Integration API | API | **Pronto** | Testado com testes automatizados (sem chamadas externas). |
| Upload de arquivos (painel) | Armazenamento | **Pronto** | Transcrições TXT/VTT/SRT/PDF/DOCX; áudio/vídeo dependem do transcritor local. |
| Google Drive | Armazenamento | **Pronto** | Implementação anterior, em uso real; ver [05](05-google-drive.md). |
| Google Meet | Reuniões | **Parcial** | Via arquivos do Meet no Drive. Google Meet API não integrada. |
| API Personalizada (REST) | API | **Parcial** | API Key, Bearer, Basic; OAuth 2.0 e importação OpenAPI não implementados. Sem teste contra API real de cliente. |
| Zoom, Microsoft Teams | Reuniões | **Beta** | Implementados conforme documentação oficial; testes de contrato; validar com conta real. |
| OneDrive/SharePoint, Dropbox, Amazon S3 (e GCS) | Armazenamento | **Beta** | Idem. GCS: detalhes de interoperabilidade não verificados. |
| Zendesk, Freshdesk, Intercom, HubSpot | Chat e suporte | **Beta** | Idem. |
| Twilio, Aircall | Telefonia | **Beta** | Idem; áudio transcrito pela OpenAI (opcional, cobrado por minuto). |
| WhatsApp Business Platform (Meta) | WhatsApp | Não implementado | Sem histórico e sem as respostas enviadas por outros sistemas no webhook. Ver doc 07. |
| Digisac, Blip, Zenvia, Huggy, Movidesk, Octadesk | Atendimento | Não implementado | Documentação oficial não verificada. Use API Personalizada ou API QualivIA. |
| Amazon Connect, Genesys, Five9, RingCentral, 3CX, Nvoip | Telefonia | Não implementado | Amazon Connect via S3; demais pela API QualivIA. |
