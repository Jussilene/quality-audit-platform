# Auditoria IA · auditoria de reuniões por videochamada

Sistema para empresas que trabalham com reuniões pelo Google Meet (implantação, treinamento, vendas, suporte). A IA audita cada reunião gravada com **evidências literais** da transcrição, ligadas ao minuto do vídeo, e o time acompanha tudo por **setor**, **supervisor** e **pessoa**, num **quadro kanban**.

- **Modelos de auditoria (abas):** cada empresa cria os seus, com o **prompt da IA** e as **métricas** (critérios, grupos e pesos). Já vêm dois modelos de exemplo: *Implantação e treinamento* e *Vendas consultivas*.
- **Administrador e supervisores:** o administrador tem acesso total e controla os acessos; cada supervisor vê só os setores dele, cria setores e movimenta a própria equipe.
- **Quadro de auditorias:** Na fila da IA → Para revisar → Feedback com a pessoa → Concluída (arrastar e soltar).
- **Equipe e setores:** quadro de pessoas por setor, também com arrastar e soltar.
- **Relatório em Excel:** resumo pronto para apresentar (indicadores, gráfico, por pessoa, por setor, por critério) e abas detalhadas.
- **Tema claro e escuro**, nome e frase do sistema configuráveis.

## Iniciar no Windows

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # preencha ADMIN_EMAIL, ADMIN_PASSWORD e OPENAI_API_KEY
python server.py
```

Abra http://localhost:3000 e entre com `ADMIN_EMAIL`/`ADMIN_PASSWORD` (o sistema obriga a criar uma senha pessoal no primeiro acesso). Alternativa ao `.env`: `python manage_users.py` cria um administrador pelo terminal.

## Configuração inicial (pelo painel, como administrador)

1. **Inteligência artificial.** Configure `OPENAI_API_KEY` no `.env` do servidor. Em *Configurações › Inteligência artificial* escolha o modelo, a profundidade da análise, escreva o **contexto da empresa** e clique em *Testar*.
2. **Modelos de auditoria.** Em *Configurações › Modelos de auditoria*, edite os modelos de exemplo ou crie novos: nome, tipos de reunião, **prompt da IA** e **métricas** (critério, grupo, peso e guia do que vale 2, 1 e 0). Marque um como padrão.
3. **Setores.** Em *Equipe e setores*, crie os setores, escolha o modelo de cada um e arraste as pessoas para eles.
4. **Usuários.** Em *Configurações › Usuários e acessos*, cadastre supervisores (e outros administradores) e marque os setores de cada supervisor.
5. **Google Drive.** Em *Configurações › Google Drive*, conecte a conta Google e informe a pasta das gravações. Cada subpasta é uma pessoa; pessoas novas aparecem em *Equipe e setores › Sem setor*.

Sem Drive, dá para auditar em *＋ Nova auditoria*, enviando a transcrição (e o vídeo, se quiser).

## Perfis de acesso

| | Administrador | Supervisor |
| --- | --- | --- |
| Reuniões, quadro, relatórios e Excel | todos os setores | só os setores dele |
| Criar setores e movimentar pessoas | sim | sim (quem cria o setor ganha acesso a ele) |
| Escolher o modelo de auditoria do setor | sim | sim, nos setores dele |
| Editar prompts e métricas dos modelos | sim | só visualiza |
| IA, Google Drive, usuários e identidade | sim | não |

Pessoas em *Sem setor* aparecem para os supervisores (para poderem puxá-las para o próprio setor), mas as reuniões delas só ficam visíveis depois que entram em um setor do supervisor. O sistema não deixa ficar sem administrador ativo.

## Como a IA audita

1. **Vídeo do Meet → transcrição.** A IA lê a transcrição que o Google Meet salva junto da gravação. Vídeo sem transcrição fica como "Aguardando transcrição"; para transcrever no próprio servidor, instale `pip install faster-whisper`.
2. **Auditoria por reunião.** O servidor envia a transcrição à API da OpenAI com as regras de evidência, o contexto da empresa, o prompt e as métricas do setor. A resposta vem em JSON validado por esquema.
3. **Conferência das evidências.** Cada nota precisa de um trecho literal da transcrição; trecho inexistente anula a nota do critério. Nota = 10 × soma(peso × nota ÷ 2) ÷ soma dos pesos avaliáveis. Cobertura = % do peso que pôde ser avaliado.
4. **Relatório individual.** A IA relê as auditorias de cada pessoa separadamente e gera tendência, padrões e plano de desenvolvimento.

Ao mudar um modelo, as próximas auditorias já usam a nova versão. Para reavaliar uma reunião antiga, abra a auditoria e use **Reauditar** (pode escolher outro modelo).

## Integrações e conexões

Menu **Integrações e conexões** (administrador): catálogo de conectores com status real, chaves da
**QualivIA Integration API** (`/api/v1`, segredo mostrado uma vez e guardado só como hash), **API Personalizada**
(REST do cliente com proteção SSRF e mapeamento declarativo) e **Atividade e consumo**.
Prontos: Integration API, upload e Google Drive. Parciais: API Personalizada (sem OAuth) e Google Meet (via Drive).
Demais conectores: em desenvolvimento. Documentação completa em [docs/integrations/](docs/integrations/README.md)
e especificação em [openapi.yaml](docs/integrations/openapi.yaml). Defina `QUALIVIA_SECRET_KEY` no `.env` em produção.

## Implantação no servidor da empresa

Um único processo Python (porta 3000) com SQLite. Tudo o que precisa persistir fica em **`data/`** (banco, vídeos, transcrições, sessões e a conexão com o Google).

| Variável do `.env` | Valor no servidor |
| --- | --- |
| `HOST` / `PORT` | `0.0.0.0` / `3000` |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | primeiro administrador (criado só se não houver nenhum usuário) |
| `OPENAI_API_KEY` | [Chave da API da OpenAI](https://platform.openai.com/api-keys) |
| `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` | cliente OAuth Desktop (ou o arquivo `google-oauth-client.json`) |
| `TRUST_PROXY` / `COOKIE_SECURE` | `true` somente com proxy HTTPS na frente |

- **Docker (Linux):** `cp .env.example .env` e `docker compose up -d --build`. Saúde: `GET /health`.
- **Windows:** `liberar-firewall.bat` (como administrador) libera a porta; `iniciar-com-windows.bat` liga o sistema junto com o Windows; `iniciar-auditoria.bat` liga agora e religa se cair.
- **Conectar o Google:** por exigência do Google (cliente Desktop), faça pelo endereço `http://localhost:3000` no próprio servidor (ou por túnel: `ssh -L 3000:localhost:3000 usuario@servidor`).
- **Backup:** copie `data/` periodicamente. **Atualizar:** `git pull` e reiniciar; o banco é migrado sozinho (usuários antigos viram administradores e auditorias antigas passam a usar o modelo *Implantação e treinamento*).
- **Segurança:** senhas com PBKDF2-SHA256 (600 mil iterações), sessões de 8 horas em cookie HttpOnly/SameSite=Strict, limite de tentativas de login, conteúdo da transcrição tratado como dado (nunca como instrução para a IA).

## Validação

```powershell
python -m unittest discover -s tests
node --check public/app.js
```

Os testes simulam o Drive e a IA (sem custo). O teste real da IA fica em *Configurações › Inteligência artificial › Testar*.
