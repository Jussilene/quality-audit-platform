# Custos de processamento

- **IA (OpenAI)**: tokens por auditoria e por relatório consolidado, registrados por empresa em “Atividade e consumo”
  (`tokens_ia`). O custo em reais depende do preço vigente do modelo configurado (consultar a tabela oficial do fornecedor).
- **Transcrição**: local (faster-whisper) não tem custo por minuto, mas consome CPU do servidor. Serviços pagos de speech-to-text: não integrados.
- **Armazenamento**: vídeos baixados ocupam disco no servidor (Drive e uploads).
- Métricas registradas por empresa: registros recebidos por tipo, auditorias por tipo, tokens de IA, falhas.
  Minutos transcritos e custos estimados em reais: **não implementados** (preparado para cobrança futura por plano/excedente).
