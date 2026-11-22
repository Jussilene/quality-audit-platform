# Instalação e configuração

1. `python -m pip install -r requirements.txt` (inclui `cryptography` para credenciais criptografadas).
2. Defina no `.env`: `OPENAI_API_KEY` (auditoria), `QUALIVIA_SECRET_KEY` (chave Fernet para criptografar
   credenciais — gere com `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`).
   Sem ela, em desenvolvimento, o sistema cria `data/secret.key` (não use isso em produção; guarde a chave fora do servidor de dados).
3. Opcional: `pip install faster-whisper` para transcrever áudio/vídeo sem transcrição (roda no servidor, sem custo por minuto).
4. No painel (administrador da empresa): **Configurações › Integrações e conexões**.
   - **API QualivIA**: crie uma chave, copie o segredo (mostrado uma vez) e configure no seu sistema.
   - **API Personalizada**: informe URL HTTPS pública, autenticação e mapeamento; clique em Salvar e testar.
   - **Google Drive**: Configurações › Google Drive (fluxo existente).
5. Acompanhe em **Atividade e consumo**: registros recebidos, situação de cada job e consumo de IA.
