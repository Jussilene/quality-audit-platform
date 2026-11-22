"""Execute no terminal para criar contas (nenhum cadastro público).

  python manage_users.py --dono            cria a conta do DONO do software (painel de clientes e planos)
  python manage_users.py --dono --redefinir redefine a senha do dono
  python manage_users.py                   cria um administrador da empresa principal
  python manage_users.py --redefinir       redefine a senha de um usuário da empresa principal
"""
import getpass
import argparse
from server import DB
import auth
import tenancy

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Gerenciar acessos no servidor local.')
    parser.add_argument('--dono', action='store_true', help='Conta do dono do software (painel de clientes e planos)')
    parser.add_argument('--redefinir', action='store_true', help='Redefinir senha e encerrar sessões')
    args = parser.parse_args()
    db = tenancy.MASTER if args.dono else DB
    quem = 'do dono' if args.dono else 'do usuário'
    print(f'Redefinir senha {quem}' if args.redefinir else ('Cadastrar conta do dono do software' if args.dono else 'Cadastrar administrador da empresa principal'))
    email = input('E-mail: ')
    password = getpass.getpass('Senha (mínimo de 12 caracteres): ')
    confirmation = getpass.getpass('Confirme a senha: ')
    if password != confirmation:
        raise SystemExit('As senhas não coincidem. Nenhuma conta foi criada.')
    try:
        if args.redefinir: auth.reset_password(db, email, password)
        else:
            if tenancy.email_in_use(auth.normalize(email)): raise ValueError('Este e-mail já está cadastrado no sistema. Use outro e-mail.')
            auth.create_manager(db, email, password, role='admin', name='Dono do sistema' if args.dono else '')
    except ValueError as exc: raise SystemExit(str(exc))
    print('Pronto. Acesse http://localhost:3000/login' + (' (você vai direto para o painel do dono)' if args.dono else ''))
