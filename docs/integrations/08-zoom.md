# Zoom

- Status real: **IMPLEMENTADO (beta): feito conforme a documentação oficial e coberto por testes de contrato com respostas simuladas; ainda não testado com conta real**
- Data da verificação da documentação: 2026-11-22
- Documentação oficial consultada:
  - https://developers.zoom.us/docs/internal-apps/s2s-oauth/
  - https://developers.zoom.us/docs/api/meetings/ (List all recordings — lido via resumo)

## O que o conector faz
1. Token: `POST https://zoom.us/oauth/token?grant_type=account_credentials&account_id=…` com Basic (Client ID:Client Secret).
2. Lista gravações: `GET https://api.zoom.us/v2/users/{usuário}/recordings?from=&to=&page_size=300&next_page_token=` em janelas de até 1 mês.
3. Usa o arquivo de legenda/transcrição **VTT** da gravação (nomes de quem falou e tempos). Sem VTT, baixa o áudio (M4A) e transcreve.
4. Download com `Authorization: Bearer`.

## Permissões
App **Server-to-Server OAuth** com escopo de leitura de gravações (`cloud_recording:read:list_user_recordings:admin` ou `recording:read:admin`).

## Limitações / não verificado
- Para arquivos `TRANSCRIPT` a documentação de arquivamento indica JSON; o conector só usa arquivos com extensão VTT. Validar com conta real.
- Lista por conta (`/accounts/.../recordings`) não existe na documentação; informe os usuários a auditar.

## Como configurar no QualivIA
Configurações › Integrações e conexões › Catálogo › **Conectar**. Preencha as credenciais, escolha o **modelo de auditoria**
(critérios + prompt da IA da sua empresa) e a frequência. “Salvar e testar” consulta a plataforma e mostra uma prévia sem
importar nada; “Importar agora” envia os registros novos para auditoria. Reimportar a mesma versão não gera auditoria duplicada.
Na 1ª importação são buscados os últimos N dias (padrão 7); depois, só o que mudou desde a última execução.
O campo **Pessoas** liga o identificador da plataforma (e-mail, ID ou telefone) ao analista do QualivIA.
