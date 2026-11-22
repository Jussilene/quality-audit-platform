# Webhooks

- **Entrada**: a Integration API recebe eventos por `POST` autenticado com chave (equivale a um webhook do seu sistema para o QualivIA).
- **Fornecedores** (Meta, Digisac, Zoom…): não implementado; verificação de assinatura será feita por conector, conforme a documentação oficial de cada um.
- **Saída** (avisar o seu sistema quando a auditoria terminar): não implementado; consulte `GET /api/v1/ingestion/jobs/{id}`.
