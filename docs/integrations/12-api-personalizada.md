# API Personalizada (REST do cliente)

**Status real: PARCIAL.** Implementado e coberto por testes automatizados com respostas simuladas; ainda não testado contra uma API real de cliente.

## O que faz
O QualivIA consulta um endpoint de listagem da API do cliente, converte cada item em atendimento (chat/WhatsApp)
pelo **mapeamento declarativo** e envia ao mesmo motor de ingestão (idempotente por `external_id`).

## Configuração (Configurações › Integrações e conexões › API Personalizada)
- URL do endpoint (HTTPS público, porta 443), autenticação: nenhuma, API Key em cabeçalho, Bearer ou Basic.
- Mapeamento por caminhos simples (`data.items`, `agent.id`, `messages`), sem scripts e sem expressões.
- Valores que identificam cliente/atendente/robô no campo “quem enviou”.
- Frequência (manual, 15 min, 1 h, diária) e modelo de auditoria.

## Segurança
- Apenas `https://` na porta 443, sem usuário/senha na URL e sem IP literal.
- O DNS é resolvido e **todos** os IPs precisam ser públicos (bloqueia localhost, redes privadas, link-local/metadata
  `169.254.169.254`, reservados e multicast). A conexão é feita no IP já validado (evita DNS rebinding), com verificação
  do certificado do domínio.
- Redirecionamentos não são seguidos; respostas acima de 5 MB são recusadas.
- Credenciais criptografadas (Fernet) no banco da empresa; nunca voltam para o navegador.

## Limitações / pendências
- OAuth 2.0, paginação automática e importação de especificação OpenAPI: **não implementados**.
- Máximo de 500 itens por consulta.
- Sistemas internos (sem acesso pela internet): use a Integration API.
