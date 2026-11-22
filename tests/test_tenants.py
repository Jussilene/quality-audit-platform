"""Multiempresa: painel do dono, dados separados por cliente, limite de acessos do plano e suspensão."""
import json
import types
import shutil
import tempfile
import threading
import unittest
import http.client
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import auth
import server
import tenancy

class TenantTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA))
        root = self.dir
        def make(id, folder=None):
            t = types.SimpleNamespace(id=id)
            base = root / ('principal' if id == tenancy.PRINCIPAL else id)
            t.db, t.media, t.photos = base / 'auditoria.sqlite', base / 'arquivos', base / 'fotos'
            for p in (t.db.parent, t.media, t.photos): p.mkdir(parents=True, exist_ok=True)
            t.state = {'running': False, 'lastSync': None, 'error': None, 'files': 0, 'root': None, 'step': ''}
            t.lock = threading.Lock(); t.rerun = threading.Event(); t.changes = {}
            return t
        self.patches = [patch.object(tenancy, 'MASTER', root / 'master.sqlite'), patch.object(tenancy, '_cache', {}),
                        patch.object(tenancy, 'Tenant', make), patch.object(server, 'DB', tenancy.PathProxy('db'))]
        for p in self.patches: p.start()
        tenancy.initialize()
        with tenancy.use(tenancy.PRINCIPAL): auth.initialize(server.DB); server.init_db()
        auth.create_manager(tenancy.MASTER, 'dona@software.com', 'SenhaDaDona12345', role='admin', name='Dona')
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        for p in self.patches: p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
    def call(self, path, body=None, cookie=''):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        c.request('POST' if body is not None else 'GET', path, body=json.dumps(body) if body is not None else None, headers={'Content-Type': 'application/json', 'Cookie': cookie})
        r = c.getresponse(); raw = r.read()
        return r.status, (json.loads(raw) if raw[:1] in (b'{', b'[') else raw), r
    def login(self, email, pw):
        st, body, r = self.call('/api/login', {'email': email, 'password': pw})
        self.assertEqual(st, 200, body)
        return r.getheader('Set-Cookie').split(';')[0], body

    def test_owner_creates_isolated_clients_with_plan_limits(self):
        owner, info = self.login('dona@software.com', 'SenhaDaDona12345')
        self.assertTrue(info['owner']); self.assertIn('owner.', owner)
        self.assertEqual(self.call('/', cookie=owner)[2].getheader('Location'), '/owner')
        st, t1, _ = self.call('/api/owner/tenants', {'name': 'Clínica Alfa', 'plan': 'Essencial', 'maxSupervisors': 1, 'maxAdmins': 1, 'price': '490,00',
                                                     'adminName': 'Ana', 'adminEmail': 'ana@alfa.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, owner)
        self.assertEqual(st, 200)
        st, t2, _ = self.call('/api/owner/tenants', {'name': 'Loja Beta', 'maxSupervisors': 3, 'adminEmail': 'bia@beta.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, owner)
        self.assertEqual(self.call('/api/owner/tenants', {'name': 'Dup', 'maxSupervisors': 1, 'adminEmail': 'ana@alfa.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, owner)[0], 400)
        # Administrador do cliente entra no ambiente dele (troca a senha temporária primeiro).
        alfa, info = self.login('ana@alfa.com', 'SenhaInicial123'); self.assertTrue(info['mustChange'])
        self.call('/api/password', {'current': 'SenhaInicial123', 'new': 'SenhaDaAnaAlfa123', 'confirm': 'SenhaDaAnaAlfa123'}, alfa)
        alfa, _ = self.login('ana@alfa.com', 'SenhaDaAnaAlfa123')
        self.call('/api/sectors', {'name': 'Vendas Alfa'}, alfa)
        st, d, _ = self.call('/api/data', cookie=alfa)
        self.assertEqual(([s['name'] for s in d['sectors']], d['plan']['maxSupervisors']), (['Vendas Alfa'], 1))
        # Limite do plano: 1 supervisor.
        new = lambda email: {'email': email, 'name': 'S', 'role': 'supervisor', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}
        self.assertEqual(self.call('/api/users', new('s1@alfa.com'), alfa)[0], 200)
        st, err, _ = self.call('/api/users', new('s2@alfa.com'), alfa)
        self.assertEqual(st, 400); self.assertIn('até 1 supervisores', err['error'])
        self.assertEqual(self.call('/api/users', dict(new('adm2@alfa.com'), role='admin'), alfa)[0], 400)  # 1 administrador no plano
        self.assertEqual(self.call('/api/users', new('bia@beta.com'), alfa)[0], 400)  # e-mail de outro cliente
        # Desativar libera a vaga; reativar respeita o limite.
        self.call('/api/users/update', {'email': 's1@alfa.com', 'active': False}, alfa)
        self.assertEqual(self.call('/api/users', new('s2@alfa.com'), alfa)[0], 200)
        self.assertEqual(self.call('/api/users/update', {'email': 's1@alfa.com', 'active': True}, alfa)[0], 400)
        # Dados separados: o outro cliente não vê nada da Alfa.
        beta, _ = self.login('bia@beta.com', 'SenhaInicial123')
        self.call('/api/password', {'current': 'SenhaInicial123', 'new': 'SenhaDaBiaBeta123', 'confirm': 'SenhaDaBiaBeta123'}, beta)
        beta, _ = self.login('bia@beta.com', 'SenhaDaBiaBeta123')
        st, d, _ = self.call('/api/data', cookie=beta)
        self.assertEqual((d['sectors'], [u['email'] for u in d['users']]), ([], []))
        self.assertFalse((self.dir / t2['id'] / 'auditoria.sqlite').samefile(self.dir / t1['id'] / 'auditoria.sqlite'))
        # Cookie de outro cliente não abre o ambiente da Alfa.
        token = beta.split('=', 1)[1].split('.', 1)[1]
        self.assertEqual(self.call('/api/data', cookie=f'auditoria_session={t1["id"]}.{token}')[0], 401)
        # Painel do dono vê o uso de cada cliente.
        st, od, _ = self.call('/api/owner/data', cookie=owner)
        alfa_row = next(t for t in od['tenants'] if t['id'] == t1['id'])
        self.assertEqual((alfa_row['usage']['supervisors'], alfa_row['max_supervisors'], alfa_row['price']), (1, 1, 490.0))
        self.assertEqual(self.call('/api/owner/data', cookie=alfa)[0], 401)  # cliente não acessa o painel do dono

    def test_suspended_client_cannot_enter(self):
        owner, _ = self.login('dona@software.com', 'SenhaDaDona12345')
        _, t, _ = self.call('/api/owner/tenants', {'name': 'Gama', 'maxSupervisors': 2, 'adminEmail': 'gil@gama.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, owner)
        gama, _ = self.login('gil@gama.com', 'SenhaInicial123')
        self.assertEqual(self.call('/api/owner/tenants/update', {'id': t['id'], 'name': 'Gama', 'maxSupervisors': 2, 'maxAdmins': 1, 'status': 'suspenso'}, owner)[0], 200)
        self.assertEqual(self.call('/api/me', cookie=gama)[1]['email'], None)  # sessão encerrada
        st, err, _ = self.call('/api/login', {'email': 'gil@gama.com', 'password': 'SenhaInicial123'})
        self.assertEqual(st, 401); self.assertIn('suspenso', err['error'])
        self.assertEqual(self.call('/api/owner/tenants/update', {'id': 'principal', 'name': 'X', 'maxSupervisors': 1, 'maxAdmins': 1, 'status': 'suspenso'}, owner)[0], 400)

    def test_crm_support_access_temp_password_and_log(self):
        owner, _ = self.login('dona@software.com', 'SenhaDaDona12345')
        _, t, _ = self.call('/api/owner/tenants', {'name': 'Delta', 'maxSupervisors': 2, 'adminEmail': 'dan@delta.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123', 'billingDay': 10, 'doc': '12.345.678/0001-90'}, owner)
        self.assertEqual(self.call('/api/login', {'email': 'dan@delta.com', 'password': 'errada'})[0], 401)
        self.login('dan@delta.com', 'SenhaInicial123')
        # Acesso de suporte: entra no ambiente do cliente sem senha, mesmo com troca de senha pendente.
        st, r, resp = self.call('/api/owner/impersonate', {'id': t['id']}, owner)
        self.assertEqual((st, r['as']), (200, 'dan@delta.com'))
        cookies = {c.split('=', 1)[0]: c.split('=', 1)[1].split(';')[0] for c in resp.headers.get_all('Set-Cookie')}
        both = f"auditoria_session={cookies['auditoria_session']}; auditoria_owner={cookies['auditoria_owner']}"
        st, d, _ = self.call('/api/data', cookie=both)
        self.assertEqual((st, d['support'], d['tenantName']), (200, True, 'Delta'))
        self.assertEqual(self.call('/api/data', cookie=f"auditoria_session={cookies['auditoria_session']}")[0], 403)  # sem o cookie do dono, vale a troca de senha
        st, r, resp = self.call('/api/support/exit', {}, both)
        self.assertTrue(r['owner'])
        back = [c for c in resp.headers.get_all('Set-Cookie') if c.startswith('auditoria_session=')][0].split(';')[0]
        self.assertEqual(self.call('/api/owner/data', cookie=back)[0], 200)
        self.assertEqual(self.call('/api/data', cookie=f"auditoria_session={cookies['auditoria_session']}")[0], 401)  # sessão de suporte encerrada
        # Senha temporária: aparece uma vez e funciona (com troca obrigatória).
        st, r, _ = self.call('/api/owner/users/password', {'id': t['id'], 'email': 'dan@delta.com'}, back)
        self.assertEqual(len(r['password']), 14)
        self.assertTrue(self.login('dan@delta.com', r['password'])[1]['mustChange'])
        # Histórico de acessos e dados do contrato.
        st, od, _ = self.call('/api/owner/data', cookie=back)
        kinds = [a['kind'] for a in od['access'] if a['tenant_id'] == t['id']]
        self.assertTrue({'login', 'falha', 'suporte', 'senha'} <= set(kinds))
        row = next(x for x in od['tenants'] if x['id'] == t['id'])
        self.assertEqual((row['billing_day'], row['doc']), (10, '12.345.678/0001-90'))
        self.assertTrue(next(u for u in row['usage']['users'] if u['email'] == 'dan@delta.com')['lastLogin'])

if __name__ == '__main__': unittest.main()
