"""Central de integrações: QualivIA Integration API, normalização, idempotência, isolamento, upload, API personalizada (SSRF)."""
import json
import shutil
import socket
import tempfile
import threading
import time
import types
import unittest
import http.client
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import auth
import integrations
import server
import tenancy

LONG = ' Vou verificar o seu pedido agora mesmo no sistema e já retorno com todas as informações sobre prazo e entrega.' * 4
def chat(ext='at-1', employee='func-10', name='Carla Atendente', extra=''):
    return {'external_id': ext, 'type': 'chat', 'employee_external_id': employee, 'employee_name': name, 'department_external_id': 'Suporte',
            'started_at': '2026-11-22T09:00:00-03:00', 'ended_at': '2026-11-22T09:15:00-03:00',
            'messages': [{'sender_type': 'customer', 'timestamp': '2026-11-22T09:00:00-03:00', 'text': 'Preciso de ajuda com meu pedido, meu e-mail é ana@cliente.com e CPF 123.456.789-09' + extra},
                         {'sender_type': 'bot', 'timestamp': '2026-11-22T09:00:05-03:00', 'text': 'Aguarde, vamos te atender.'},
                         {'sender_type': 'employee', 'timestamp': '2026-11-22T09:00:40-03:00', 'text': 'Olá! Sou a Carla.' + LONG},
                         {'sender_type': 'internal', 'timestamp': '2026-11-22T09:01:00-03:00', 'text': 'nota interna que não vai para a IA'}]}

def fake_ai(system, task, content, schema):
    if task.startswith('TAREFA: AUDITAR'):
        ids = schema['properties']['criteria']['items']['properties']['id']['enum']
        return ({'type': None, 'client': '', 'participants': [], 'summary': 'ok', 'topics': [], 'strengths': [], 'risks': [], 'plan': [], 'focus': '',
                 'criteria': [{'id': i, 'score': 2, 'evidence': 'Olá! Sou a Carla.', 'timestamp': '', 'reason': 'ok', 'suggestion': ''} for i in ids]}, 'r1')
    return ({'summary': 'r', 'trend': 'Estável', 'strengths': [], 'improvements': [], 'patterns': [], 'byType': [], 'plan': [], 'managerNotes': [], 'highlight': '',
             'managerReading': '', 'mission': '', 'drill': '', 'modelPhrase': ''}, 'r2')

class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA)); root = self.dir
        def make(id, folder=None):
            t = types.SimpleNamespace(id=id); base = root / id
            t.db, t.media, t.photos = base / 'auditoria.sqlite', base / 'arquivos', base / 'fotos'
            for p in (t.db.parent, t.media, t.photos): p.mkdir(parents=True, exist_ok=True)
            t.state = {'running': False, 'lastSync': None, 'error': None, 'files': 0, 'root': None, 'step': ''}
            t.lock = threading.Lock(); t.rerun = threading.Event(); t.changes = {}
            return t
        self.patches = [patch.object(tenancy, 'MASTER', root / 'master.sqlite'), patch.object(tenancy, '_cache', {}), patch.object(tenancy, 'Tenant', make),
                        patch.object(server, 'DB', tenancy.PathProxy('db')), patch.object(server, 'MEDIA', tenancy.PathProxy('media')),
                        patch.object(server, 'ask_ai', side_effect=fake_ai), patch.object(server.ai, 'api_key', return_value='k'),
                        patch.object(server, 'transcriber_available', return_value=False)]
        for p in self.patches: p.start()
        tenancy.initialize(); integrations._rate.clear()
        with tenancy.use(tenancy.PRINCIPAL):
            auth.initialize(server.DB); server.init_db()
            auth.create_manager(server.DB, 'adm@empresa.com', 'SenhaDoAdmin1234')
        auth.create_manager(tenancy.MASTER, 'dona@software.com', 'SenhaDaDona12345')
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.admin = self.login('adm@empresa.com', 'SenhaDoAdmin1234')
    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        for p in self.patches: p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
    def req(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.request(method, path, body=data, headers=dict({'Content-Type': 'application/json'}, **(headers or {})))
        r = c.getresponse(); out = r.read()
        return r.status, (json.loads(out) if out[:1] in (b'{', b'[') else out)
    def login(self, email, pw):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        c.request('POST', '/api/login', body=json.dumps({'email': email, 'password': pw}), headers={'Content-Type': 'application/json'})
        r = c.getresponse(); r.read(); return r.getheader('Set-Cookie').split(';')[0]
    def key(self, cookie=None, scopes=None, days=30):
        st, k = self.req('POST', '/api/integrations/keys', {'name': 'Sistema X', 'scopes': scopes, 'days': days}, {'Cookie': cookie or self.admin})
        self.assertEqual(st, 200, k); return k
    def bearer(self, k): return {'Authorization': 'Bearer ' + k['secret']}
    def wait(self, jid, key, until=('auditada', 'sem_conteudo', 'erro', 'aguardando_transcricao')):
        for _ in range(60):
            st, j = self.req('GET', '/api/v1/ingestion/jobs/' + jid, headers=self.bearer(key))
            if j['job']['status'] in until: return j['job']
            time.sleep(0.1)
        self.fail('job não terminou: ' + str(j))

class ApiTests(Base):
    def test_key_lifecycle_scopes_and_errors(self):
        k = self.key()
        self.assertTrue(k['secret'].startswith('qvk_principal_'))
        st, ov = self.req('GET', '/api/integrations', headers={'Cookie': self.admin})
        self.assertNotIn(k['secret'], json.dumps(ov))  # o segredo nunca volta a aparecer
        self.assertEqual(self.req('GET', '/api/v1/integrations/status', headers=self.bearer(k))[0], 200)
        self.assertEqual(self.req('GET', '/api/v1/integrations/status')[0], 401)
        self.assertEqual(self.req('GET', '/api/v1/integrations/status', headers={'Authorization': 'Bearer qvk_principal_' + 'x' * 40})[0], 401)
        ro = self.key(scopes=['ingest:read'])
        st, err = self.req('POST', '/api/v1/ingestion/conversations', chat(), self.bearer(ro))
        self.assertEqual((st, err['error']['code']), (403, 'forbidden'))
        self.assertEqual(self.req('POST', '/api/integrations/keys/revoke', {'id': k['id']}, {'Cookie': self.admin})[0], 200)
        self.assertEqual(self.req('GET', '/api/v1/integrations/status', headers=self.bearer(k))[0], 401)
        st, err = self.req('POST', '/api/v1/ingestion/conversations', raw=b'{nao-json', headers=self.bearer(self.key()))
        self.assertEqual((st, err['error']['code']), (400, 'invalid_json'))

    def test_chat_ingestion_audit_idempotency_and_reaudit(self):
        k = self.key()
        st, r = self.req('POST', '/api/v1/ingestion/conversations', chat(), self.bearer(k))
        self.assertEqual((st, r['duplicate']), (202, False))
        job = self.wait(r['job']['id'], k)
        self.assertEqual(job['status'], 'auditada')
        st, a = self.req('GET', '/api/v1/audits/' + job['meeting_id'], headers=self.bearer(k))
        audit = a['audit']
        self.assertEqual((audit['analyst'], audit['channel'], audit['templateName'], audit['score']), ('Carla Atendente', 'chat', 'Atendimento por chat e WhatsApp', 10.0))
        with tenancy.use(tenancy.PRINCIPAL):
            m = server.meeting(job['meeting_id'])
            self.assertIn('[e-mail]', m['transcript']); self.assertIn('[CPF]', m['transcript'])  # dados pessoais mascarados antes da IA
            self.assertNotIn('nota interna', m['transcript']); self.assertIn('Robô:', m['transcript'])
            self.assertEqual(m['metrics']['primeira_resposta_s'], 40)
            self.assertEqual(server.sectors(), [])  # setor "Suporte" não existe: pessoa entra sem setor
        st, r2 = self.req('POST', '/api/v1/ingestion/conversations', chat(), self.bearer(k))
        self.assertEqual((st, r2['duplicate'], r2['job']['id']), (200, True, job['id']))  # reenvio idêntico não reaudita
        st, r3 = self.req('POST', '/api/v1/ingestion/conversations', chat(extra=' (cliente voltou a escrever)'), self.bearer(k))
        self.assertEqual(r3['duplicate'], False)
        self.wait(r3['job']['id'], k)
        st, a = self.req('GET', '/api/v1/audits/' + job['meeting_id'], headers=self.bearer(k))
        self.assertEqual(a['audit']['version'], 2)
        st, jobs = self.req('GET', '/api/v1/ingestion/jobs?limit=1', headers=self.bearer(k))
        self.assertEqual(len(jobs['data']), 1)

    def test_unassigned_employee_metadata_only_call_and_delete(self):
        k = self.key(scopes=['ingest:write', 'ingest:read', 'records:delete'])
        st, r = self.req('POST', '/api/v1/ingestion/conversations', chat('at-2', employee='', name=''), self.bearer(k))
        job = self.wait(r['job']['id'], k)
        st, a = self.req('GET', '/api/v1/audits/' + job['meeting_id'], headers=self.bearer(k))
        self.assertEqual(a['audit']['analyst'], server.UNASSIGNED)  # sem evidência, não atribui a ninguém
        st, m = self.req('POST', '/api/meetings/assign', {'id': job['meeting_id'], 'analyst': 'Bruno'}, {'Cookie': self.admin})
        self.assertEqual((st, m['analyst']), (200, 'Bruno'))
        st, r = self.req('POST', '/api/v1/ingestion/calls', {'external_id': 'lig-1', 'employee_name': 'Bruno', 'duration_seconds': 120}, self.bearer(k))
        job = self.wait(r['job']['id'], k)
        self.assertEqual(job['status'], 'sem_conteudo'); self.assertIn('Somente metadados', job['error'])
        for bad, msg in (({'type': 'chat'}, 'external_id'), ({'external_id': 'x', 'messages': [{'sender_type': 'alien', 'text': 'oi'}]}, 'sender_type'), ({'external_id': 'x', 'messages': []}, 'mensagens')):
            st, err = self.req('POST', '/api/v1/ingestion/conversations', bad, self.bearer(k))
            self.assertEqual(st, 400); self.assertIn(msg, err['error']['message'])
        st, d = self.req('DELETE', '/api/v1/records/call/lig-1', headers=self.bearer(k))
        self.assertEqual((st, d['deleted']), (200, 1))
        self.assertEqual(self.req('DELETE', '/api/v1/records/call/lig-1', headers=self.bearer(self.key()))[0], 403)  # sem permissão records:delete

    def test_file_upload_with_signed_url(self):
        k = self.key()
        text = ('[00:00:05] Ana: Olá! Sou a Carla.' + LONG).encode()
        st, up = self.req('POST', '/api/v1/ingestion/files', {'filename': 'reuniao.txt', 'size': len(text), 'type': 'meeting', 'external_id': 'reu-1', 'employee_name': 'Ana'}, self.bearer(k))
        self.assertEqual(st, 201)
        self.assertEqual(self.req('PUT', up['upload_url'], raw=b'curto', headers={'Content-Type': 'application/octet-stream'})[0], 400)  # tamanho diferente
        st, r = self.req('PUT', up['upload_url'], raw=text, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(st, 202)  # tamanho errado não consome o link; o envio correto é aceito
        self.assertEqual(self.req('PUT', up['upload_url'], raw=text, headers={'Content-Type': 'application/octet-stream'})[0], 403)  # link de uso único
        self.assertEqual(self.wait(up['job_id'], k)['status'], 'auditada')
        fake = b'isto nao e um video'
        st, up = self.req('POST', '/api/v1/ingestion/files', {'filename': 'gravacao.mp4', 'size': len(fake), 'type': 'meeting', 'external_id': 'reu-2'}, self.bearer(k))
        st, err = self.req('PUT', up['upload_url'], raw=fake, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual((st, err['error']['code']), (400, 'invalid_file'))
        mp4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 100
        st, up = self.req('POST', '/api/v1/ingestion/files', {'filename': 'gravacao.mp4', 'size': len(mp4), 'type': 'meeting', 'external_id': 'reu-3'}, self.bearer(k))
        self.req('PUT', up['upload_url'], raw=mp4, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(self.wait(up['job_id'], k)['status'], 'aguardando_transcricao')  # vídeo sem transcrição e sem transcritor: avisa
        self.assertEqual(self.req('POST', '/api/v1/ingestion/files', {'filename': 'virus.exe', 'size': 10, 'external_id': 'x'}, self.bearer(k))[0], 400)

    def test_usage_and_rate_limit(self):
        k = self.key()
        st, r = self.req('POST', '/api/v1/ingestion/conversations', chat('u-1'), self.bearer(k)); self.wait(r['job']['id'], k)
        st, ov = self.req('GET', '/api/integrations', headers={'Cookie': self.admin})
        self.assertEqual((ov['usage']['ingestao_chat']['events'], ov['usage']['auditoria_chat']['events']), (1, 1))
        for _ in range(3): integrations.rate_limit('kx', per_minute=3)
        self.assertFalse(integrations.rate_limit('kx', per_minute=3))

class TenantIsolationTests(Base):
    def test_keys_and_records_are_isolated_per_company(self):
        owner = self.login('dona@software.com', 'SenhaDaDona12345')
        st, t = self.req('POST', '/api/owner/tenants', {'name': 'Beta', 'maxSupervisors': 1, 'adminEmail': 'bia@beta.com', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123'}, {'Cookie': owner})
        with tenancy.use(t['id']): auth.reset_password(server.DB, 'bia@beta.com', 'SenhaDaBiaBeta123')
        beta = self.login('bia@beta.com', 'SenhaDaBiaBeta123')
        ka, kb = self.key(), self.key(beta)
        self.assertTrue(kb['secret'].startswith(f"qvk_{t['id']}_"))
        st, r = self.req('POST', '/api/v1/ingestion/conversations', chat('segredo-beta'), self.bearer(kb)); jb = self.wait(r['job']['id'], kb)
        self.assertEqual(self.req('GET', '/api/v1/ingestion/jobs/' + jb['id'], headers=self.bearer(ka))[0], 404)
        self.assertEqual(self.req('GET', '/api/v1/audits/' + jb['meeting_id'], headers=self.bearer(ka))[0], 404)
        forged = {'Authorization': 'Bearer ' + ka['secret'].replace('qvk_principal_', f"qvk_{t['id']}_")}
        self.assertEqual(self.req('GET', '/api/v1/integrations/status', headers=forged)[0], 401)  # trocar a empresa na chave não funciona
        st, d = self.req('GET', '/api/data', headers={'Cookie': self.admin})
        self.assertFalse(any(m.get('externalId') == 'segredo-beta' for m in d['meetings']))

class CustomApiTests(unittest.TestCase):
    def test_ssrf_protection(self):
        for url, msg in (('http://exemplo.com/api', 'HTTPS'), ('https://127.0.0.1/api', 'domínio'), ('https://169.254.169.254/latest', 'domínio'),
                         ('https://exemplo.com:8443/api', 'porta'), ('https://user:pw@exemplo.com/api', 'usuário')):
            with self.assertRaisesRegex(ValueError, msg): integrations.safe_get(url)
        for ip in ('10.0.0.5', '127.0.0.1', '169.254.169.254', '192.168.1.10', '::1'):
            with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))]):
                with self.assertRaisesRegex(ValueError, 'rede interna'): integrations.safe_get('https://api.cliente.com.br/conversas')

    def test_declarative_mapping(self):
        cfg = integrations.validate_custom({'url': 'https://api.cliente.com.br/v1/tickets', 'auth': 'bearer', 'kind': 'whatsapp',
                                            'mapping': {'items_path': 'data.items', 'external_id': 'id', 'employee_external_id': 'agent.id', 'employee_name': 'agent.name',
                                                        'messages_path': 'messages', 'message_text': 'body', 'message_sender': 'from', 'message_timestamp': 'at'}})
        data = {'data': {'items': [{'id': 77, 'agent': {'id': 'a1', 'name': 'Rita'}, 'messages': [{'from': 'contact', 'body': 'Oi', 'at': '2026-11-22T10:00:00Z'}, {'from': 'agent', 'body': 'Olá!', 'at': '2026-11-22T10:00:30Z'}]}]}}
        recs = integrations.map_records(cfg, data)
        self.assertEqual((recs[0]['external_id'], recs[0]['employee_name'], [m['sender_type'] for m in recs[0]['messages']]), ('77', 'Rita', ['customer', 'employee']))
        norm = integrations.normalize(recs[0]['type'], recs[0], 'api-personalizada')
        self.assertEqual(norm['kind'], 'whatsapp'); self.assertIn('Atendente: Olá!', norm['transcript'])
        with self.assertRaises(ValueError): integrations.get_path(data, 'data.__import__("os")')
        with self.assertRaises(ValueError): integrations.validate_custom({'url': 'http://x', 'mapping': {}})

    def test_secret_encryption(self):
        token = integrations.encrypt({'token': 'segredo-123'})
        self.assertNotIn('segredo-123', token)
        self.assertEqual(integrations.decrypt(token)['token'], 'segredo-123')

if __name__ == '__main__': unittest.main()
