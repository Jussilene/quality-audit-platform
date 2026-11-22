# WhatsApp Business Platform (Cloud API da Meta)

- Status real: **NÃO IMPLEMENTADO (decisão técnica)**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/components
  - https://developers.facebook.com/docs/graph-api/webhooks/getting-started

## Por que não há conector direto
- A Meta informa que as notificações de webhook **não podem ser consultadas depois**: não há API de histórico.
- O webhook entrega as mensagens dos clientes; as respostas enviadas pelo sistema de atendimento da empresa não chegam por ele.
  Um conector direto auditaria só um lado da conversa.

## Como auditar WhatsApp
- Pela plataforma de atendimento conectada ao número (HubSpot, Zendesk, Intercom…), que guarda os dois lados, ou
- pelo próprio sistema que envia as respostas, usando a **API QualivIA** com `"type": "whatsapp"`.
