# Sincronização

- Google Drive: varredura completa periódica (`SYNC_INTERVAL_MINUTES`) + consulta de alterações (`CHANGES_POLL_SECONDS`), por empresa ativa.
- API Personalizada: no mesmo ciclo, conexões com frequência configurada são consultadas quando venceu o intervalo.
- Integration API: tempo real (cada envio vira um job).
- Deduplicação: (origem, tipo, `external_id`) + hash do conteúdo. Reprocessa só quando o conteúdo muda, o job falhou ou aguardava IA.
- Registro: última importação e quantidade por conexão; jobs com situação e erro; consumo por empresa.
- Limitações: sem fila externa nem backoff persistente entre reinícios; reprocessamento após erro é feito no próximo envio/consulta.
