# Arquitetura geral

```
 Origens                       Captura/normalização (integrations.py)        Motor único (server.py)
 ─────────                     ────────────────────────────────────          ───────────────────────
 Upload no painel ───────────┐
 Google Drive / Meet ────────┤ (sync existente: vídeo + transcrição)  ─┐
 QualivIA Integration API ───┤ normalize(): valida, ordena mensagens,   ├─► audit() → finalize()
 API Personalizada (REST) ───┘ mascara dados pessoais, calcula métricas │   critérios, pesos, N/A,
                                 ingest(): job idempotente → fila        ┘   evidência literal conferida
                                 process_job(): funcionário, modelo do canal          │
                                                                                     ▼
                                                     Painel: quadro, relatórios, espelho, Excel, planos
```

- **Multiempresa** (`tenancy.py`): cada empresa tem banco SQLite e pastas próprias. Integrações, chaves, jobs,
  vínculos de funcionário e consumo ficam no banco da empresa. A empresa de uma requisição da API vem da chave.
- **Registro normalizado** (gravado como reunião/atendimento): empresa, origem (`origin`), tipo (`channel`: chat,
  whatsapp, meeting, call), id externo, funcionário, setor, participantes, data, transcrição com tempo por fala,
  métricas (1ª resposta, tempo médio de resposta, transferências), tags, CSAT, modelo e versão dos critérios,
  status de processamento (`ingest_jobs.status`) e de revisão (etapas do quadro).
- **Fila**: jobs persistidos em `ingest_jobs` e processados em threads em segundo plano (sem Redis/RabbitMQ nesta
  versão). Um job que falhou pode ser reenviado (o reenvio do mesmo conteúdo após erro é reprocessado).
- **Modelos por canal**: “Atendimento por chat e WhatsApp” e “Ligações telefônicas” são criados uma vez em cada
  empresa e podem ser editados. Reuniões usam o modelo do setor do analista.
