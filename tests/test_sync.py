import json
import base64
from urllib.parse import urlparse, parse_qs
import shutil
import tempfile
import threading
import unittest
import uuid
import http.client
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import auth
import server

TRANSCRIPT = ('[00:00:05] Ana: Bom dia! Hoje vamos treinar o módulo de agenda para você criar uma agenda sozinho.\n'
              '[00:02:30] Cliente: Perfeito, hoje a recepção ainda usa planilha e queremos sair dela este mês.\n'
              '[00:03:10] Ana: Então vamos criar juntos a primeira agenda e depois você repete sozinho.\n'
              '[00:05:10] Cliente: Consegui criar a agenda sem ajuda.\n[00:09:00] Ana: Próximo passo: cadastrar os médicos até sexta.')
FOLDER = server.FOLDER

class FakeResponse:
    def __init__(self, data=None, content=b''): self.data, self.content, self.ok, self.status_code = data, content, True, 200
    def json(self): return self.data
    def raise_for_status(self): pass
    def iter_content(self, n): yield self.content
    def __enter__(self): return self
    def __exit__(self, *a): pass

class FakeDrive:
    """Pasta Auditoria com dois analistas; Ana tem vídeo + transcrição da mesma reunião (padrão Meet)."""
    def __init__(self):
        self.tree = {
            'root': [{'id': 'fa', 'name': 'Ana Souza', 'mimeType': FOLDER}, {'id': 'fb', 'name': 'Bruno Lima', 'mimeType': FOLDER}, {'id': 'aud', 'name': 'Auditoria', 'mimeType': FOLDER}],
            # Dentro de "Auditoria": atalho para a pasta de outra analista e atalho repetido para a Ana (não pode duplicar).
            'aud': [{'id': 's1', 'name': 'Fabiane Araujo', 'mimeType': server.SHORTCUT, 'shortcutDetails': {'targetId': 'fc', 'targetMimeType': FOLDER}},
                    {'id': 's2', 'name': 'Ana Souza', 'mimeType': server.SHORTCUT, 'shortcutDetails': {'targetId': 'fa', 'targetMimeType': FOLDER}}],
            'fc': [{'id': 't3', 'name': 'Onboarding Loja - Transcrição', 'mimeType': server.GDOC, 'modifiedTime': '2026-10-22T13:00:00Z'}],
            'fa': [{'id': 'v1', 'name': 'Treino Clínica (2026-10-20 10:00 GMT-3).mp4', 'mimeType': 'video/mp4', 'modifiedTime': '2026-10-20T13:00:00Z', 'size': '11'},
                   {'id': 't1', 'name': 'Treino Clínica (2026-10-20 10:00 GMT-3) - Transcrição', 'mimeType': server.GDOC, 'modifiedTime': '2026-10-20T13:05:00Z'}],
            'fb': [{'id': 'v2', 'name': 'Acompanhamento Loja.mp4', 'mimeType': 'video/mp4', 'modifiedTime': '2026-10-21T13:00:00Z', 'size': '11'}]}
    def get(self, url, params=None, **kw):
        if url.endswith('/files'):
            parent = params['q'].split("'")[1]
            return FakeResponse({'files': [dict(f) for f in self.tree.get(parent, [])]})
        id = url.split('/files/')[1].split('/')[0]
        return FakeResponse(content=TRANSCRIPT.encode() if id.startswith('t') else b'fake-video!')

CRITERIA = [c['id'] for c in server.tpl.DEFAULTS[0]['criteria']]

def fake_ai(system, task, content, schema):
    if task.startswith('TAREFA: AUDITAR'):
        assert 'Implantação e treinamento' in system and schema['properties']['criteria']['items']['properties']['id']['enum'] == CRITERIA
        return ({'type': 'Treinamento', 'client': 'Clínica', 'summary': 'ok', 'strengths': [], 'risks': [], 'plan': [],
                 'topics': [{'title': 'Agenda', 'timestamp': '', 'quote': 'Consegui criar a agenda sem ajuda.'}],
                 'criteria': [{'id': x, 'score': 2, 'evidence': 'Consegui criar a agenda sem ajuda.', 'timestamp': '', 'reason': '', 'suggestion': ''} for x in CRITERIA]}, 'c1')
    if task.startswith('TAREFA: LEITURA DO GESTOR'):
        return ({'reading': 'Equipe no caminho.', 'priority': 'Próximo passo com data.', 'groupTraining': [], 'people': []}, 'c3')
    # Relatório individual: o conteúdo enviado à IA é de um único analista.
    assert sum(name in content for name in ('Ana Souza', 'Bruno Lima', 'Fabiane Araujo')) == 1
    return ({'summary': 'Relatório', 'trend': 'Estável', 'plan': []}, 'c2')

class SyncTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA))
        self.patches = [patch.object(server, 'DB', self.dir / 'db.sqlite'), patch.object(server, 'MEDIA', self.dir / 'arquivos'),
                        patch.object(server, 'google_session', return_value=FakeDrive()), patch.object(server, 'ask_ai', side_effect=fake_ai),
                        patch.object(server, 'transcriber_available', return_value=False), patch.object(server.ai, 'api_key', return_value='sk-test')]
        for p in self.patches: p.start()
        server.init_db(); auth.initialize(server.DB)
        server.save_setting('DRIVE_ROOT_FOLDER_ID', 'root')
    def tearDown(self):
        for p in self.patches: p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_sync_pairs_video_and_transcript_and_reports_per_analyst(self):
        server.sync()
        self.assertIsNone(server.STATE['error'])
        ms = {m['analyst']: m for m in server.records()}
        ana = server.meeting(ms['Ana Souza']['id'])
        self.assertEqual(ana['status'], 'Auditada')
        self.assertEqual(ana['date'], '2026-10-20')
        self.assertEqual(ana['title'], 'Treino Clínica (2026-10-20 10:00 GMT-3)')
        self.assertEqual({f['id'] for f in ana['files']}, {'v1', 't1'})
        self.assertEqual(ana['video']['id'], 'v1')
        self.assertTrue(ana['topics'][0]['pos'] and ana['topics'][0]['timestamp'] == '00:05:10')
        self.assertEqual(ms['Bruno Lima']['status'], 'Aguardando transcrição')
        self.assertEqual(ms['Fabiane Araujo']['status'], 'Auditada')
        self.assertEqual(len(server.records()), 3)
        self.assertEqual(set(server.reports()), {'Ana Souza', 'Fabiane Araujo'})
        self.assertFalse(any(r.get('error') for r in server.reports().values()))
        self.assertTrue(all(Path(r['local']).exists() for r in map(server.file_row, ('v1', 't1', 'v2'))))
        # Arquivo removido do Drive sai do banco e do disco.
        drive = FakeDrive(); drive.tree['fb'] = []
        with patch.object(server, 'google_session', return_value=drive):
            local = server.file_row('v2')['local']; server.sync()
        self.assertIsNone(server.file_row('v2')); self.assertFalse(Path(local).exists())
        self.assertEqual({m['analyst'] for m in server.records()}, {'Ana Souza', 'Fabiane Araujo'})

    def test_recurring_meet_room_pairs_each_session_by_creation_time(self):
        name = '2026-10-30_ana-empresa.com.br_ebp-xwif-rof_'
        def f(id, kind, created):
            return {'id': id, 'name': name + ('Gravacao.mp4' if kind == 'video' else 'Transcricao.txt'), 'kind': kind, 'parent': 'p', 'createdTime': '2026-10-30T' + created + 'Z'}
        files = [f('v1', 'video', '16:30:58'), f('t1', 'transcript', '16:31:02'), f('t-avulsa', 'transcript', '16:34:02'),
                 f('v2', 'video', '16:37:00'), f('t2', 'transcript', '16:37:04'), f('v3', 'video', '18:41:42'), f('t3', 'transcript', '18:41:46')]
        pairs = [sorted(x['id'] for x in m) for m in server.pair_meetings(files)]
        self.assertEqual(pairs, [['t1', 'v1'], ['t-avulsa'], ['t2', 'v2'], ['t3', 'v3']])

    def test_media_requires_login_and_supports_range(self):
        server.sync()
        auth.create_manager(server.DB, 'g@empresa.com', 'SenhaForteDeTeste1')
        token, _ = auth.login(server.DB, 'g@empresa.com', 'SenhaForteDeTeste1', 'sync-test')
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            def get(path, headers={}):
                c = http.client.HTTPConnection('127.0.0.1', httpd.server_port); c.request('GET', path, headers=headers)
                r = c.getresponse(); return r.status, r.read(), r
            self.assertEqual(get('/media/v1')[0], 401)
            auth_header = {'Cookie': 'auditoria_session=' + token}
            status, body, r = get('/media/v1', dict(auth_header, Range='bytes=5-'))
            self.assertEqual((status, body, r.getheader('Content-Range')), (206, b'video!', 'bytes 5-10/11'))
            status, body, _ = get('/api/files', auth_header)
            self.assertEqual(len(json.loads(body)['files']), 4)
        finally: httpd.shutdown(); httpd.server_close()

    def test_manual_upload_and_audit_survive_sync(self):
        auth.create_manager(server.DB, 'g@empresa.com', 'SenhaForteDeTeste1')
        token, _ = auth.login(server.DB, 'g@empresa.com', 'SenhaForteDeTeste1', 'manual-test')
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            def post(path, body, headers):
                c = http.client.HTTPConnection('127.0.0.1', httpd.server_port)
                c.request('POST', path, body=body, headers=dict(headers, Cookie='auditoria_session=' + token))
                r = c.getresponse(); return r.status, json.loads(r.read())
            st, t = post('/api/upload', TRANSCRIPT.encode(), {'X-File-Name': 'reuni%C3%A3o.txt', 'X-Analyst': 'Carla%20Dias'})
            self.assertEqual((st, t['kind']), (200, 'transcript'))
            st, v = post('/api/upload', b'video-bytes', {'X-File-Name': 'reuniao.mp4', 'X-Analyst': 'Carla%20Dias'})
            self.assertEqual(post('/api/upload', b'x', {'X-File-Name': 'virus.exe'})[0], 400)
            st, m = post('/api/audit', json.dumps({'analyst': 'Carla Dias', 'title': 'Treino', 'date': '2026-10-30', 'transcriptFile': t['id'], 'videoFile': v['id']}), {'Content-Type': 'application/json'})
            self.assertEqual((st, m['status'], m['video']['id']), (200, 'Auditada', v['id']))
            # Vídeo enviado depois, pela tela da reunião, substitui/anexa a gravação.
            st, v2 = post('/api/upload', b'outro-video', {'X-File-Name': 'gravacao.mp4', 'X-Analyst': 'Carla%20Dias'})
            self.assertEqual(post('/api/meeting/video', json.dumps({'id': m['id'], 'videoFile': v2['id']}), {'Content-Type': 'application/json'})[0], 200)
            self.assertEqual(server.meeting(m['id'])['video']['id'], v2['id'])
            self.assertEqual(post('/api/meeting/video', json.dumps({'id': m['id'], 'videoFile': t['id']}), {'Content-Type': 'application/json'})[0], 400)
        finally: httpd.shutdown(); httpd.server_close()
        server.sync()
        full = server.meeting(m['id'])
        self.assertEqual({f['id'] for f in full['files']}, {t['id'], v['id'], v2['id']})
        self.assertTrue(all(f['stored'] for f in full['files']))

    def test_google_oauth_connect_flow(self):
        client = self.dir / 'oauth.json'
        client.write_text(json.dumps({'installed': {'client_id': 'cid', 'client_secret': 'sec'}}))
        payload = base64.urlsafe_b64encode(json.dumps({'email': 'equipe@empresa.com'}).encode()).decode().rstrip('=')
        class Token:
            ok = True
            def json(self): return {'refresh_token': 'rt', 'scope': server.SCOPES[0] + ' openid', 'id_token': 'h.' + payload + '.s'}
        with patch.object(server, 'OAUTH_FILE', client), patch('requests.post', return_value=Token()) as post:
            with self.assertRaises(ValueError): server.oauth_start('192.168.0.10:3000', 'g@empresa.com')
            url = server.oauth_start('localhost:3000', 'g@empresa.com')
            q = parse_qs(urlparse(url).query)
            self.assertEqual((q['redirect_uri'][0], q['access_type'][0], q['code_challenge_method'][0]), ('http://localhost:3000/oauth/callback', 'offline', 'S256'))
            self.assertEqual(server.oauth_finish(q['state'][0], 'code123'), 'equipe@empresa.com')
            self.assertEqual(post.call_args.kwargs['data']['code_verifier'] != '', True)
            with self.assertRaises(ValueError): server.oauth_finish(q['state'][0], 'code123')  # state só vale uma vez
            self.assertTrue(server.drive_ready())
            self.assertEqual(server.configured()['oauthEmail'], 'equipe@empresa.com')
            server.oauth_disconnect()
            self.assertEqual(server.configured()['oauthEmail'], '')

class CopyDrive(FakeDrive):
    """Drive que também grava: registra pastas criadas, cópias e itens enviados à lixeira na pasta dos supervisores."""
    def __init__(self):
        super().__init__(); self.tree['sup'] = []; self.calls = []; self.n = 0
    def get(self, url, params=None, **kw):
        q = (params or {}).get('q', '')
        if 'appProperties' in q:
            origin = q.split("value='")[1].split("'")[0]
            return FakeResponse({'files': [dict(f) for f in self.tree.get(q.split("'")[1], []) if f.get('appProperties', {}).get('origem') == origin]})
        return super().get(url, params, **kw)
    def request(self, method, url, params=None, json=None, **kw):
        self.calls.append((method, url.rsplit('/files', 1)[1], json)); self.n += 1; id = 'c%d' % self.n
        if method == 'POST': self.tree.setdefault(json['parents'][0], []).append(dict(json, id=id))
        r = FakeResponse({'id': id}); r.content = b'{}'; return r

class MirrorTests(SyncTests):
    def setUp(self):
        super().setUp(); self.drive = CopyDrive()
        self.more = [patch.object(server, 'google_session', return_value=self.drive), patch.object(server, 'can_write', return_value=True)]
        for p in self.more: p.start()
        server.save_setting('DRIVE_MIRROR_FOLDER_ID', 'sup')
    def tearDown(self):
        for p in self.more: p.stop()
        super().tearDown()
    def test_copies_each_file_once_into_analyst_folder(self):
        server.sync()
        copies = [c for c in self.drive.calls if c[1].endswith('/copy')]
        self.assertEqual(sorted(c[1].split('/')[1] for c in copies), ['t1', 't3', 'v1', 'v2'])
        folders = {f['name'] for f in self.drive.tree['sup']}
        self.assertEqual(folders, {'Ana Souza', 'Bruno Lima', 'Fabiane Araujo'})
        # Nova rodada sem mudanças: nada é copiado de novo, nem com a base local apagada.
        server.sync()
        with server.connect() as c: c.execute('DELETE FROM mirror')
        server.sync()
        self.assertEqual(len([c for c in self.drive.calls if c[1].endswith('/copy')]), 4)
        self.assertIsNone(server.STATE['mirrorError'])
    def test_changed_original_replaces_copy(self):
        server.sync()
        self.drive.tree['fa'][1]['modifiedTime'] = '2026-10-20T14:00:00Z'
        server.sync()
        copies = [c for c in self.drive.calls if c[1] == '/t1/copy']
        self.assertEqual(len(copies), 2)
        self.assertTrue(any(c[0] == 'PATCH' and c[2] == {'trashed': True} for c in self.drive.calls))

if __name__ == '__main__': unittest.main()
