import json
import uuid
import threading
import unittest
import http.client
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import auth
import server

class DeployTests(unittest.TestCase):
    def setUp(self):
        self.db = server.DATA / ('test-' + uuid.uuid4().hex + '.sqlite')
        auth.initialize(self.db)
        self.patch = patch.object(server, 'DB', self.db); self.patch.start(); server.init_db()
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close(); self.patch.stop(); self.db.unlink(missing_ok=True)
    def call(self, method, path, body=None, headers={}):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=dict({'Content-Type': 'application/json'}, **headers))
        r = c.getresponse(); raw = r.read()
        return r.status, (json.loads(raw) if raw[:1] in (b'{', b'[') else raw), r

    def test_first_admin_only_when_empty_and_must_change_password(self):
        self.assertTrue(auth.bootstrap_admin(self.db, 'admin@empresa.com', 'SenhaTemporaria123'))
        self.assertFalse(auth.bootstrap_admin(self.db, 'outro@empresa.com', 'SenhaTemporaria123'))  # já existe usuário
        self.assertEqual(auth.list_managers(self.db), ['admin@empresa.com'])
        st, body, r = self.call('POST', '/api/login', {'email': 'admin@empresa.com', 'password': 'SenhaTemporaria123'})
        self.assertEqual((st, body['mustChange']), (200, True))
        cookie = {'Cookie': r.getheader('Set-Cookie').split(';')[0]}
        # Com senha temporária, nada além da troca de senha é liberado.
        self.assertEqual(self.call('GET', '/api/data', headers=cookie)[0], 403)
        self.assertEqual(self.call('POST', '/api/sync', {}, cookie)[0], 403)
        self.assertEqual(self.call('POST', '/api/password', {'current': 'SenhaTemporaria123', 'new': 'SenhaTemporaria123', 'confirm': 'SenhaTemporaria123'}, cookie)[0], 400)
        st, body, _ = self.call('POST', '/api/password', {'current': 'SenhaTemporaria123', 'new': 'MinhaSenhaPessoal1', 'confirm': 'MinhaSenhaPessoal1'}, cookie)
        self.assertEqual(st, 200)
        st, body, r = self.call('POST', '/api/login', {'email': 'admin@empresa.com', 'password': 'MinhaSenhaPessoal1'})
        self.assertEqual((st, body['mustChange']), (200, False))
        self.assertEqual(self.call('GET', '/api/data', headers={'Cookie': r.getheader('Set-Cookie').split(';')[0]})[0], 200)

    def test_manager_created_by_manager_must_change(self):
        auth.create_manager(self.db, 'g@empresa.com', 'SenhaDoGestor123')
        token, _ = auth.login(self.db, 'g@empresa.com', 'SenhaDoGestor123', 'deploy-test')
        st, _, _ = self.call('POST', '/api/users', {'email': 'novo@empresa.com', 'name': 'Novo', 'role': 'supervisor', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, {'Cookie': 'auditoria_session=' + token})
        self.assertEqual(st, 200)
        self.assertTrue(auth.must_change(self.db, 'novo@empresa.com'))
        self.assertFalse(auth.must_change(self.db, 'g@empresa.com'))

    def test_health_and_https_proxy_origin(self):
        self.assertEqual(self.call('GET', '/health')[:2], (200, {'ok': True}))
        auth.create_manager(self.db, 'g@empresa.com', 'SenhaDoGestor123')
        token, _ = auth.login(self.db, 'g@empresa.com', 'SenhaDoGestor123', 'deploy-test2')
        h = {'Cookie': 'auditoria_session=' + token, 'Host': 'auditoria.empresa.local'}
        self.assertEqual(self.call('POST', '/api/review', {'id': 'x'}, dict(h, Origin='https://auditoria.empresa.local'))[0], 404)
        self.assertEqual(self.call('POST', '/api/review', {'id': 'x'}, dict(h, Origin='https://site-malicioso.com'))[0], 403)

if __name__ == '__main__': unittest.main()
