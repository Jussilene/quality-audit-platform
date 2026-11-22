"""Esqueci a senha (código por e-mail), foto de perfil de administrador/supervisor e etapa "Sem conteúdo avaliável"."""
import io
import json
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

class AccountTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA))
        self.patches = [patch.object(server, 'DB', self.dir / 'db.sqlite'), patch.dict('os.environ', {'SMTP_HOST': 'smtp.teste', 'SMTP_FROM': 'nao-responda@teste.com'})]
        for p in self.patches: p.start()
        auth.initialize(server.DB); server.init_db(); server.FORGOT_HITS.clear()
        auth.create_manager(server.DB, 'sup@empresa.com', 'SenhaDoSuper1234', role='supervisor', name='Sara')
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        for p in self.patches: p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
    def call(self, path, body, headers={}):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        c.request('POST', path, body=raw, headers=dict({'Content-Type': 'application/json'}, **headers))
        r = c.getresponse(); return r.status, json.loads(r.read() or b'{}')

    def test_forgot_password_with_email_code(self):
        sent = []
        with patch.object(server, 'send_mail', side_effect=lambda to, subject, text, html: sent.append((to, text))):
            st, r = self.call('/api/password/forgot', {'email': 'ninguem@empresa.com'})
            self.assertEqual((st, sent), (200, []))  # não revela se o e-mail existe nem envia nada
            st, r2 = self.call('/api/password/forgot', {'email': 'SUP@empresa.com'})
            self.assertEqual((st, r2['message']), (200, r['message']))
        self.assertEqual(sent[0][0], 'sup@empresa.com')
        import re
        code = re.search(r'(\d{6})', sent[0][1]).group(1)
        self.assertEqual(self.call('/api/password/reset', {'email': 'sup@empresa.com', 'code': '000000' if code != '000000' else '111111', 'password': 'NovaSenhaSegura123', 'confirm': 'NovaSenhaSegura123'})[0], 400)
        self.assertEqual(self.call('/api/password/reset', {'email': 'sup@empresa.com', 'code': code, 'password': 'curta', 'confirm': 'curta'})[0], 400)
        st, r = self.call('/api/password/reset', {'email': 'sup@empresa.com', 'code': code, 'password': 'NovaSenhaSegura123', 'confirm': 'NovaSenhaSegura123'})
        self.assertEqual(st, 200)
        auth.login(server.DB, 'sup@empresa.com', 'NovaSenhaSegura123', 'acc-test')
        self.assertEqual(self.call('/api/password/reset', {'email': 'sup@empresa.com', 'code': code, 'password': 'OutraSenhaSegura1', 'confirm': 'OutraSenhaSegura1'})[0], 400)  # código só vale uma vez

    def test_code_expires_after_five_wrong_attempts(self):
        code = auth.create_reset_code(server.DB, 'sup@empresa.com')
        with self.assertRaises(ValueError): auth.create_reset_code(server.DB, 'sup@empresa.com')  # aguarde 1 minuto
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            with self.assertRaises(ValueError): auth.reset_with_code(server.DB, 'sup@empresa.com', wrong, 'NovaSenhaSegura123')
        with self.assertRaises(ValueError): auth.reset_with_code(server.DB, 'sup@empresa.com', code, 'NovaSenhaSegura123')  # bloqueado

    def test_without_smtp_explains(self):
        with patch.dict('os.environ', {'SMTP_HOST': ''}):
            st, r = self.call('/api/password/forgot', {'email': 'sup@empresa.com'})
        self.assertEqual(st, 400); self.assertIn('e-mail não está configurado', r['error'])

    def test_profile_photo_and_empty_stage(self):
        from PIL import Image
        token = 'auditoria_session=' + auth.login(server.DB, 'sup@empresa.com', 'SenhaDoSuper1234', 'acc-photo')[0]
        buf = io.BytesIO(); Image.new('RGB', (300, 500), (22, 77, 142)).save(buf, 'PNG')
        st, r = self.call('/api/me/photo', buf.getvalue(), {'Cookie': token, 'Content-Type': 'image/png'})
        self.assertEqual(st, 200)
        self.assertEqual(auth.get_user(server.DB, 'sup@empresa.com')['photo'], r['photo'])
        auth.create_manager(server.DB, 'outro@empresa.com', 'SenhaDoOutro1234', role='supervisor')
        self.assertEqual(self.call('/api/me/photo', buf.getvalue(), {'Cookie': token, 'Content-Type': 'image/png', 'X-User': 'outro@empresa.com'})[0], 403)
        self.assertEqual(self.call('/api/me/photo/delete', {}, {'Cookie': token})[0], 200)
        self.assertFalse((server.PHOTOS / r['photo']).exists())
        server.save({'id': 'v1', 'analyst': 'Ana', 'title': 't', 'date': '2026-11-01', 'status': server.EMPTY}, '')
        self.assertEqual(server.records()[0]['stage'], 'semconteudo')

if __name__ == '__main__': unittest.main()
