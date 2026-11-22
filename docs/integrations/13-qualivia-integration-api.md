# QualivIA Integration API (v1)

**Status real: PRONTO** (testes automatizados de autenticação, escopos, idempotência, isolamento entre empresas, upload e erros).
Especificação completa: [openapi.yaml](openapi.yaml).

## Autenticação e escopos
- `Authorization: Bearer qvk_<empresa>_<segredo>`. Criada em Configurações › Integrações e conexões › API QualivIA.
- O segredo é mostrado **uma vez**; o QualivIA guarda apenas o hash SHA-256.
- Escopos: `ingest:write` (enviar), `ingest:read` (consultar), `records:delete` (excluir). Validade de 30 dias a 2 anos, ou sem vencimento. Revogação imediata.
- A empresa é determinada pela chave (o hash é conferido no banco daquela empresa). Trocar o identificador da empresa na chave invalida a chave.
- Limite: 120 requisições/minuto por chave (HTTP 429).

## Endpoints
| Método | Caminho | Uso |
|---|---|---|
| POST | `/api/v1/ingestion/conversations` | Atendimento de chat/WhatsApp (`type`: chat ou whatsapp) |
| POST | `/api/v1/ingestion/meetings` | Reunião com `transcript` ou `segments` |
| POST | `/api/v1/ingestion/calls` | Ligação com transcrição/segmentos (só metadados = sem conteúdo avaliável) |
| POST | `/api/v1/ingestion/files` | Cria link assinado (uso único, 15 min) para enviar arquivo de até 2 GB |
| PUT | `/api/v1/uploads/{token}` | Envia o arquivo (sem Authorization) |
| GET | `/api/v1/ingestion/jobs` | Lista jobs (`limit`, `cursor`) |
| GET | `/api/v1/ingestion/jobs/{id}` | Situação do job |
| GET | `/api/v1/audits/{id}` | Auditoria (nota, cobertura, critérios, evidências) |
| GET | `/api/v1/integrations/status` | Testa a chave |
| DELETE | `/api/v1/records/{tipo}/{external_id}` | Exclui o registro e a auditoria |

## Processamento
1. Validação e normalização: mensagens ordenadas por horário; rótulos Cliente/Atendente/Robô/Mensagem automática;
   notas internas descartadas; tempo de 1ª resposta e médio calculados; e-mails, telefones, CPF e CNPJ mascarados.
2. Idempotência: mesmo `external_id` + mesmo conteúdo → `200 duplicate=true` (sem nova auditoria). Conteúdo alterado → nova versão.
3. Funcionário: vínculo `employee_external_id` → analista; se não houver vínculo, usa `employee_name`; sem nenhum dos dois,
   fica “Sem responsável identificado” para associação manual no painel (o vínculo é lembrado).
4. Auditoria com o motor existente e o modelo do canal (ou `template_id`). Sem conteúdo suficiente → `sem_conteudo`.
5. Status do job: `na_fila`, `processando`, `auditada`, `sem_conteudo`, `aguardando_ia`, `aguardando_upload`, `aguardando_transcricao`, `erro`.

## Pendências
- Webhook de conclusão (callback para o sistema do cliente): **não implementado** — consulte o job.
- Cabeçalho `Idempotency-Key`: não usado; a idempotência é pelo `external_id` + conteúdo.
