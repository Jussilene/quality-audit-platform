# Segurança e LGPD

Implementado:
- Isolamento por empresa no backend (banco e pastas separados; rotas resolvem a empresa pela sessão ou pela chave).
- Chaves de API só por hash; credenciais de integração criptografadas (Fernet/AES-128-CBC + HMAC) com chave mestra fora do banco.
- OAuth Google com `state` e PKCE (fluxo existente).
- Proteção SSRF na API Personalizada (ver doc 12). Upload por link assinado, de uso único, com validade e tamanho exato,
  extensão permitida e assinatura do arquivo conferida (vídeo/áudio falsificado é recusado).
- Minimização: notas internas descartadas; e-mail, telefone, CPF e CNPJ mascarados antes da IA (padrão ligado).
- Registro de acessos (login, falhas, suporte) no painel do dono; revisão humana das auditorias (etapas, revisão, desconsiderar nota).
- Exclusão de registros pela API (`records:delete`) e desconexão de integrações (apaga a credencial).

Pendente / recomendado:
- HTTPS obrigatório na publicação (proxy com TLS; `COOKIE_SECURE=true`).
- Política de retenção automática configurável (hoje a exclusão é manual/por API).
- Verificação de assinatura de webhooks de fornecedores (depende dos conectores nativos).
- Definição jurídica de papéis (o QualivIA atua como **operador**; a empresa cliente é **controladora**), base legal e
  finalidade — validar com assessoria jurídica e refletir no contrato.
