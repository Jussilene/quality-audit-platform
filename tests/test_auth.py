import tempfile
import uuid
import threading
import unittest
import sqlite3
import http.client
import json
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import auth
import server

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.db = server.DATA / ('test-' + uuid.uuid4().hex + '.sqlite')
        auth.initialize(self.db)
        auth.create_manager(self.db, 'gestora@empresa.com', 'UmaSenhaDeTeste123!')
    def tearDown(self): self.db.unlink(missing_ok=True)
    def test_password_not_stored_plaintext_and_wrong_login(self):
        with auth.connection(self.db) as c:
            row=c.execute('SELECT password_hash FROM managers').fetchone()
        self.assertNotEqual(row[0], 'UmaSenhaDeTeste123!')
        with self.assertRaises(ValueError): auth.login(self.db,'gestora@empresa.com','errada','wrong')
    def test_session_logout_reset_and_expiry(self):
        token,email=auth.login(self.db,'GESTORA@empresa.com','UmaSenhaDeTeste123!','valid')
        cookie='auditoria_session='+token
        self.assertEqual(auth.current_user(self.db,cookie),email)
        auth.logout(self.db,cookie)
        self.assertIsNone(auth.current_user(self.db,cookie))
        token,_=auth.login(self.db,email,'UmaSenhaDeTeste123!','valid')
        auth.reset_password(self.db,email,'UmaNovaSenha12345!')
        self.assertIsNone(auth.current_user(self.db,'auditoria_session='+token))
        token,_=auth.login(self.db,email,'UmaNovaSenha12345!','valid')
        with auth.connection(self.db) as c: c.execute('UPDATE sessions SET expires=0')
        self.assertIsNone(auth.current_user(self.db,'auditoria_session='+token))
    def test_http_protection_login_and_logout(self):
        with patch.object(server,'DB',self.db):
            httpd=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
            thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
            client=http.client.HTTPConnection('127.0.0.1',httpd.server_port)
            def request(method,path,body=None,cookie=None):
                headers={'Content-Type':'application/json'}
                if cookie: headers['Cookie']=cookie
                client.request(method,path,json.dumps(body) if body else None,headers)
                response=client.getresponse(); raw=response.read()
                return response,raw
            try:
                r,_=request('GET','/'); self.assertEqual(r.status,303)
                r,_=request('GET','/api/data'); self.assertEqual(r.status,401)
                r,_=request('POST','/api/sync',{}); self.assertEqual(r.status,401)
                r,_=request('POST','/api/review',{}); self.assertEqual(r.status,401)
                r,_=request('GET','/login'); self.assertEqual(r.status,200)
                r,_=request('POST','/api/login',{'email':'gestora@empresa.com','password':'UmaSenhaDeTeste123!'})
                self.assertEqual(r.status,200); cookie=r.getheader('Set-Cookie')
                self.assertIn('HttpOnly',cookie); self.assertIn('SameSite=Strict',cookie)
                r,raw=request('GET','/api/me',cookie=cookie)
                self.assertEqual(json.loads(raw)['email'],'gestora@empresa.com')
                r,_=request('GET','/',cookie=cookie); self.assertEqual(r.status,200)
                r,_=request('POST','/api/logout',{},cookie); self.assertEqual(r.status,200)
                r,_=request('GET','/api/data',cookie=cookie); self.assertEqual(r.status,401)
            finally: client.close();httpd.shutdown();httpd.server_close();thread.join()

if __name__=='__main__': unittest.main()
