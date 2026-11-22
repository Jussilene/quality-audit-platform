"""Conectores nativos: testes de contrato com respostas simuladas no formato da documentação oficial de cada fornecedor.
Nenhuma chamada sai para a internet. Conferem URL, autenticação, paginação/estado e a conversão para o formato do QualivIA."""
import base64
import json
import time
import unittest
from unittest.mock import patch

import connectors
import integrations
import server
import tenancy
from tests.test_integrations import Base, LONG

class Resp:
    def __init__(self, data=None, status=200, content=None):
        self.status_code = status; self._data = data
        self.content = content if content is not None else json.dumps(data).encode()
    def json(self):
        if self._data is None: raise ValueError('not json')
        return self._data
    def iter_content(self, n): yield self.content
    def __enter__(self): return self
    def __exit__(self, *a): pass

class Fake:
    """Sessão HTTP simulada: responde pela primeira rota cujo trecho aparece na URL; registra cada chamada."""
    def __init__(self, routes): self.routes = routes; self.calls = []
    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        for m, part, resp in self.routes:
            if m == method and part in url: return resp(url, kw) if callable(resp) else resp
        raise AssertionError(f'Chamada inesperada: {method} {url}')
    def get(self, url, **kw): return self.request('GET', url, **kw)
    def post(self, url, **kw): return self.request('POST', url, **kw)

def run(pid, cfg, sec, routes, test=False):
    fake = Fake(routes)
    with patch.object(connectors, 'HTTP', lambda: fake):
        items, state = connectors.run(pid, cfg, sec, test)
        loaded = [it['_load']() if it.get('_load') else None for it in items]
    return items, state, fake, loaded

def basic(user, pw): return 'Basic ' + base64.b64encode(f'{user}:{pw}'.encode()).decode()

class Contracts(unittest.TestCase):
    def test_zendesk(self):
        routes = [('GET', '/incremental/tickets/cursor?start_time=', Resp({'tickets': [
                      {'id': 7, 'status': 'solved', 'subject': 'Pedido atrasado', 'assignee_id': 2, 'created_at': '2026-11-20T10:00:00Z', 'updated_at': '2026-11-20T11:00:00Z', 'tags': ['vip'], 'via': {'channel': 'web'}},
                      {'id': 8, 'status': 'open', 'assignee_id': 2}], 'after_cursor': 'CUR1', 'end_of_stream': True})),
                  ('GET', '/tickets/7/comments', Resp({'comments': [
                      {'author_id': 1, 'public': True, 'plain_body': 'Meu pedido não chegou', 'created_at': '2026-11-20T10:00:00Z'},
                      {'author_id': 2, 'public': False, 'plain_body': 'nota interna', 'created_at': '2026-11-20T10:01:00Z'},
                      {'author_id': 2, 'public': True, 'plain_body': 'Olá! Vou verificar.', 'created_at': '2026-11-20T10:02:00Z'}], 'meta': {'has_more': False}})),
                  ('GET', '/users/show_many?ids=', Resp({'users': [{'id': 1, 'name': 'Cliente', 'role': 'end-user'}, {'id': 2, 'name': 'Carla', 'role': 'agent'}]}))]
        items, state, fake, _ = run('zendesk', {'subdomain': 'acme', 'email': 'adm@acme.com', 'only_closed': True}, {'api_token': 'tok'}, routes)
        self.assertTrue(fake.calls[0][1].startswith('https://acme.zendesk.com/api/v2/incremental/tickets/cursor?start_time='))
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], basic('adm@acme.com/token', 'tok'))
        self.assertEqual(len(items), 1)                      # ticket aberto ignorado
        it = items[0]
        self.assertEqual((it['external_id'], it['employee_name'], it['employee_external_id']), ('7', 'Carla', '2'))
        self.assertEqual([m['sender_type'] for m in it['messages']], ['customer', 'internal', 'employee'])
        self.assertEqual(state['cursor'], 'CUR1')
        rec = integrations.normalize(it['type'], dict(it), 'zendesk')
        self.assertNotIn('nota interna', rec['transcript'])  # nota interna não vai para a IA
        with self.assertRaises(connectors.ConnectorError): connectors.run('zendesk', {'subdomain': 'evil.com/x'}, {'api_token': 't'})

    def test_digisac_detects_prefix_and_maps_messages(self):
        users = Resp({'data': [{'id': 'u1', 'name': 'Jussi'}]})
        routes = [('GET', 'acme.digisac.app/api/v1/users', Resp(status=404)), ('GET', 'acme.digisac.app/v1/users', users),
                  ('GET', '/v1/tickets?', Resp({'data': [{'id': 't1', 'protocol': '2026-0001', 'isOpen': False, 'userId': 'u1', 'startedAt': '2099-01-01T10:00:00Z', 'endedAt': '2099-01-01T10:20:00Z', 'updatedAt': '2099-01-01T10:20:00Z'},
                                                         {'id': 't2', 'isOpen': True, 'updatedAt': '2099-01-01T10:00:00Z'}], 'lastPage': 1})),
                  ('GET', '/v1/messages?', Resp({'data': [
                      {'ticketId': 't1', 'type': 'ticket', 'text': None, 'timestamp': '2099-01-01T10:00:00Z'},
                      {'ticketId': 't1', 'type': 'chat', 'isFromMe': True, 'isFromBot': True, 'text': 'Olá! Escolha uma opção', 'timestamp': '2099-01-01T10:00:01Z'},
                      {'ticketId': 't1', 'type': 'chat', 'isFromMe': False, 'text': 'Quero 2ª via do boleto', 'timestamp': '2099-01-01T10:00:30Z'},
                      {'ticketId': 't1', 'type': 'comment', 'isFromMe': True, 'userId': 'u1', 'text': 'cliente recorrente', 'timestamp': '2099-01-01T10:01:00Z'},
                      {'ticketId': 't1', 'type': 'chat', 'isFromMe': True, 'userId': 'u1', 'text': 'Claro, já envio!', 'timestamp': '2099-01-01T10:02:00Z'}]}))]
        with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('104.18.1.1', 443))]):
            items, state, fake, _ = run('digisac', {'url': 'acme.digisac.app'}, {'token': 'DT'}, routes)
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], 'Bearer DT')
        self.assertEqual(state['prefix'], '/v1')
        tk = next(c for c in fake.calls if '/tickets?' in c[1])[1]
        self.assertIn('where%5BisOpen%5D=false', tk); self.assertIn('where%5BupdatedAt%5D%5B%24gte%5D=', tk)
        self.assertEqual(len(items), 1); it = items[0]
        self.assertEqual((it['type'], it['employee_name'], it['external_id']), ('whatsapp', 'Jussi', 't1'))
        self.assertEqual([m['sender_type'] for m in it['messages']], ['bot', 'customer', 'internal', 'employee'])
        with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('10.0.0.5', 443))]):
            with self.assertRaises(connectors.ConnectorError): connectors.run('digisac', {'url': 'https://interno.empresa.com'}, {'token': 'x'})

    def test_freshdesk(self):
        routes = [('GET', '/api/v2/tickets?', Resp([{'id': 3, 'status': 4, 'subject': 'Troca', 'responder_id': 9, 'created_at': '2026-11-20T10:00:00Z', 'updated_at': '2026-11-20T12:00:00Z', 'description_text': 'Quero trocar'},
                                                     {'id': 4, 'status': 2}])),
                  ('GET', '/tickets/3/conversations', Resp([{'body_text': 'Claro, vou ajudar', 'incoming': False, 'private': False, 'user_id': 9, 'created_at': '2026-11-20T10:05:00Z'},
                                                            {'body_text': 'privado', 'incoming': False, 'private': True, 'user_id': 9, 'created_at': '2026-11-20T10:06:00Z'}])),
                  ('GET', '/api/v2/agents/9', Resp({'contact': {'name': 'Bruno'}}))]
        items, _, fake, _ = run('freshdesk', {'domain': 'acme', 'only_closed': True}, {'api_key': 'KEY'}, routes)
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], basic('KEY', 'X'))
        self.assertIn('https://acme.freshdesk.com/api/v2/tickets?updated_since=', fake.calls[0][1])
        self.assertEqual(len(items), 1); it = items[0]
        self.assertEqual(it['employee_name'], 'Bruno')
        self.assertEqual([m['sender_type'] for m in it['messages']], ['customer', 'employee', 'internal'])

    def test_intercom(self):
        routes = [('POST', '/conversations/search', Resp({'conversations': [{'id': '55', 'state': 'closed'}, {'id': '56', 'state': 'open'}], 'pages': {}})),
                  ('GET', '/conversations/55', Resp({'id': '55', 'created_at': 1763632800, 'updated_at': 1763636400, 'admin_assignee_id': 77,
                      'source': {'body': '<p>Preciso de ajuda</p>', 'author': {'type': 'user', 'name': 'Ana'}},
                      'conversation_parts': {'conversation_parts': [{'part_type': 'comment', 'body': '<p>Olá, <b>Ana</b>!</p>', 'author': {'type': 'admin', 'name': 'Paula'}, 'created_at': 1763632900},
                                                                    {'part_type': 'note', 'body': 'nota', 'author': {'type': 'admin', 'name': 'Paula'}, 'created_at': 1763632950},
                                                                    {'part_type': 'close', 'body': None, 'author': {'type': 'admin'}}]}}))]
        items, _, fake, _ = run('intercom', {'only_closed': True}, {'token': 'TK'}, routes)
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], 'Bearer TK')
        self.assertEqual(fake.calls[0][2]['json']['query'], {'field': 'updated_at', 'operator': '>', 'value': fake.calls[0][2]['json']['query']['value']})
        it = items[0]
        self.assertEqual((it['employee_external_id'], it['employee_name']), ('77', 'Paula'))
        self.assertEqual([(m['sender_type'], m['text']) for m in it['messages']], [('customer', 'Preciso de ajuda'), ('employee', 'Olá, Ana !'), ('internal', 'nota')])

    def test_hubspot(self):
        routes = [('GET', '/conversations/v3/conversations/threads?', Resp({'results': [{'id': '900', 'status': 'CLOSED', 'createdAt': '2099-01-01T10:00:00Z', 'latestMessageTimestamp': '2099-01-01T10:10:00Z', 'assignedTo': 'A-5'}]})),
                  ('GET', '/threads/900/messages', Resp({'results': [
                      {'type': 'MESSAGE', 'text': 'Oi, quero cancelar', 'senders': [{'actorId': 'V-1', 'name': 'Cliente'}], 'createdAt': '2099-01-01T10:00:00Z'},
                      {'type': 'COMMENT', 'text': 'interno', 'senders': [{'actorId': 'A-5'}], 'createdAt': '2099-01-01T10:01:00Z'},
                      {'type': 'MESSAGE', 'text': 'Posso ajudar!', 'senders': [{'actorId': 'A-5', 'name': 'Rita'}], 'createdAt': '2099-01-01T10:02:00Z'},
                      {'type': 'THREAD_STATUS_CHANGE'}]}))]
        items, _, fake, _ = run('hubspot', {'only_closed': True}, {'token': 'PAT'}, routes)
        self.assertTrue(fake.calls[0][1].startswith('https://api.hubspot.com/conversations/v3/conversations/threads?'))
        it = items[0]
        self.assertEqual([m['sender_type'] for m in it['messages']], ['customer', 'internal', 'employee'])
        self.assertEqual((it['employee_external_id'], it['employee_name']), ('A-5', 'Rita'))

    def test_zoom_uses_vtt_and_s2s_token(self):
        vtt = b'WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\nCarla: Bom dia, tudo bem?\n\n2\n00:00:05.000 --> 00:00:07.000\nCliente: Tudo certo.\n'
        routes = [('POST', 'zoom.us/oauth/token?grant_type=account_credentials&account_id=ACC', Resp({'access_token': 'ZT', 'expires_in': 3600})),
                  ('GET', 'api.zoom.us/v2/users/carla@acme.com/recordings?', Resp({'meetings': [{'uuid': 'u==1', 'id': 123, 'topic': 'Onboarding', 'start_time': '2026-11-20T13:00:00Z', 'duration': 30, 'host_email': 'carla@acme.com',
                      'recording_files': [{'id': 'f1', 'file_type': 'MP4', 'file_extension': 'MP4', 'download_url': 'https://zoom.us/rec/download/mp4'},
                                          {'id': 'f2', 'file_type': 'TRANSCRIPT', 'file_extension': 'VTT', 'download_url': 'https://zoom.us/rec/download/vtt'}]}], 'next_page_token': ''})),
                  ('GET', 'zoom.us/rec/download/vtt', Resp(content=vtt))]
        items, _, fake, loaded = run('zoom', {'account_id': 'ACC', 'client_id': 'CID', 'users': 'carla@acme.com', 'initial_days': 5, 'people_map': {'carla@acme.com': 'Carla Souza'}}, {'client_secret': 'SEC'}, routes)
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], basic('CID', 'SEC'))
        self.assertEqual(fake.calls[1][2]['headers']['Authorization'], 'Bearer ZT')
        self.assertEqual(items[0]['employee_name'], 'Carla Souza')   # vínculo pela lista “Pessoas”
        self.assertEqual(loaded[0][0], 'text')
        segs = connectors.parse_captions(loaded[0][1].decode())
        self.assertEqual(segs[0], {'speaker': 'Carla', 'start_seconds': 1, 'text': 'Bom dia, tudo bem?'})

    def test_teams_transcripts_with_speaker_fallback(self):
        routes = [('POST', 'login.microsoftonline.com/contoso.onmicrosoft.com/oauth2/v2.0/token', lambda u, kw: Resp({'access_token': 'GT'}) if kw['data']['scope'] == 'https://graph.microsoft.com/.default' else Resp(status=400)),
                  ('GET', '/users/ana%40contoso.com?$select=id,displayName', Resp({'id': '11111111-2222-3333-4444-555555555555', 'displayName': 'Ana'})),
                  ('GET', "getAllTranscripts(meetingOrganizerUserId='11111111-2222-3333-4444-555555555555',startDateTime=", Resp({'value': [{'id': 'T1', 'meetingId': 'M1', 'createdDateTime': '2026-11-20T10:00:00Z'}]})),
                  ('GET', '/onlineMeetings/M1/transcripts/T1/content?$format=text/vtt', Resp(status=403)),
                  ('GET', '/onlineMeetings/M1/transcripts/T1/content', Resp(content=b'texto sem falantes'))]
        items, _, fake, loaded = run('microsoft-teams', {'tenant_id': 'contoso.onmicrosoft.com', 'client_id': 'C', 'organizers': 'ana@contoso.com'}, {'client_secret': 'S'}, routes)
        self.assertEqual((items[0]['external_id'], items[0]['employee_name']), ('T1', 'Ana'))
        self.assertEqual(loaded[0][1], b'texto sem falantes')
        self.assertEqual(fake.calls[-1][2]['headers']['Accept'], 'application/vnd.microsoft.graph.transcript+text')

    def test_twilio_recordings(self):
        sid = 'AC' + 'a' * 32
        routes = [('GET', f'/Accounts/{sid}/Recordings.json?', Resp({'recordings': [{'sid': 'RE1', 'call_sid': 'CA1', 'status': 'completed', 'duration': '95', 'date_created': 'Thu, 20 Nov 2026 10:00:00 +0000'}], 'next_page_uri': None})),
                  ('GET', f'/Accounts/{sid}/Calls/CA1.json', Resp({'direction': 'inbound', 'from': '+5511911112222', 'to': '+5511933334444', 'start_time': 'Thu, 20 Nov 2026 10:00:00 +0000'})),
                  ('GET', f'/Accounts/{sid}/Recordings/RE1.mp3', Resp(content=b'ID3audio'))]
        items, _, fake, loaded = run('twilio', {'account_sid': sid, 'people_map': {'+5511933334444': 'Ana'}}, {'auth_token': 'TT'}, routes)
        self.assertEqual(fake.calls[0][2]['auth'], (sid, 'TT'))
        self.assertIn('DateCreated%3E=', fake.calls[0][1])
        it = items[0]
        self.assertEqual((it['type'], it['employee_name'], it['duration_seconds']), ('call', 'Ana', 95))
        self.assertEqual(loaded[0][0], 'audio')
        with self.assertRaises(connectors.ConnectorError): connectors.run('twilio', {'account_sid': 'xx'}, {'auth_token': 't'})

    def test_aircall(self):
        routes = [('GET', 'api.aircall.io/v1/calls?', Resp({'calls': [{'id': 42, 'recording': 'https://files.aircall.io/rec42.mp3', 'direction': 'inbound', 'started_at': 1763632800, 'duration': 60, 'raw_digits': '+55 11 9999', 'user': {'id': 7, 'name': 'Léo'}},
                                                                    {'id': 43, 'recording': None}], 'meta': {'next_page_link': None}})),
                  ('GET', 'files.aircall.io/rec42.mp3', Resp(content=b'ID3x'))]
        items, _, fake, loaded = run('aircall', {'api_id': 'ID'}, {'api_token': 'TK'}, routes)
        self.assertEqual(fake.calls[0][2]['headers']['Authorization'], basic('ID', 'TK'))
        self.assertEqual(len(items), 1); self.assertEqual(items[0]['employee_name'], 'Léo')
        self.assertEqual(loaded[0], ('audio', b'ID3x', 'aircall_42.mp3'))

    def test_dropbox_onedrive_s3(self):
        dbx = [('POST', 'api.dropboxapi.com/oauth2/token', Resp({'access_token': 'DT'})),
               ('POST', '/2/files/list_folder', Resp({'entries': [{'.tag': 'folder', 'name': 'Ana', 'path_display': '/Gravacoes/Ana'},
                   {'.tag': 'file', 'id': 'id:1', 'name': 'reuniao.vtt', 'path_display': '/Gravacoes/Ana/reuniao.vtt', 'server_modified': '2099-01-01T00:00:00Z', 'rev': 'r1'},
                   {'.tag': 'file', 'id': 'id:2', 'name': 'foto.png', 'path_display': '/Gravacoes/Ana/foto.png', 'server_modified': '2099-01-01T00:00:00Z'}], 'has_more': False, 'cursor': 'c'})),
               ('POST', 'content.dropboxapi.com/2/files/download', lambda u, kw: Resp(content=b'WEBVTT') if json.loads(kw['headers']['Dropbox-API-Arg']) == {'path': 'id:1'} else Resp(status=400))]
        items, _, fake, loaded = run('dropbox', {'app_key': 'K', 'path': '/Gravacoes'}, {'app_secret': 'S', 'refresh_token': 'R'}, dbx)
        self.assertEqual(fake.calls[0][2]['data']['grant_type'], 'refresh_token')
        self.assertEqual(fake.calls[1][2]['json'], {'path': '/Gravacoes', 'recursive': True, 'limit': 2000})
        self.assertEqual([(i['external_id'], i['employee_name']) for i in items], [('id:1', 'Ana')])
        self.assertEqual(loaded[0][1], b'WEBVTT')

        od = [('POST', '/oauth2/v2.0/token', Resp({'access_token': 'GT'})),
              ('GET', "/drives/D1/root:/Grava%C3%A7%C3%B5es:/children", Resp({'value': [{'id': 'F1', 'name': 'Bia', 'folder': {}}]})),
              ('GET', '/drives/D1/items/F1/children', Resp({'value': [{'id': 'X1', 'name': 'call.mp3', 'file': {}, 'lastModifiedDateTime': '2099-01-01T00:00:00Z', 'eTag': 'e1'}]})),
              ('GET', '/drives/D1/items/X1/content', Resp(content=b'ID3'))]
        items, _, fake, loaded = run('onedrive', {'tenant_id': 'tenant1', 'client_id': 'c', 'drive_id': 'D1', 'folder': 'Gravações', 'content': 'call'}, {'client_secret': 's'}, od)
        self.assertEqual([(i['type'], i['employee_name'], i['version']) for i in items], [('call', 'Bia', 'e1')])

        xml = b'''<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>false</IsTruncated>
          <Contents><Key>connect/Ana/ligacao1.wav</Key><LastModified>2099-01-01T00:00:00.000Z</LastModified><ETag>"abc"</ETag><Size>10</Size></Contents>
          <Contents><Key>connect/readme.md</Key><LastModified>2099-01-01T00:00:00.000Z</LastModified></Contents></ListBucketResult>'''
        s3 = [('GET', 'https://gravacoes.s3.sa-east-1.amazonaws.com/?', Resp(content=xml)),
              ('GET', 'https://gravacoes.s3.sa-east-1.amazonaws.com/connect/Ana/ligacao1.wav', Resp(content=b'RIFF'))]
        items, _, fake, loaded = run('s3', {'provider': 'aws', 'bucket': 'gravacoes', 'region': 'sa-east-1', 'prefix': 'connect/', 'access_key': 'AKIA'}, {'secret_key': 'SK'}, s3)
        self.assertTrue(fake.calls[0][2]['headers']['Authorization'].startswith('AWS4-HMAC-SHA256 Credential=AKIA/'))
        self.assertIn('list-type=2', fake.calls[0][1])
        self.assertEqual([(i['external_id'], i['employee_name']) for i in items], [('connect/Ana/ligacao1.wav', 'Ana')])
        self.assertEqual(loaded[0][0], 'audio')

    def test_sigv4_known_vector(self):
        # Exemplo oficial da AWS (GET Object, chave de exemplo da documentação "Signature Calculations ... Authorization Header").
        from datetime import datetime, timezone
        with patch.object(connectors, 'datetime') as d:
            d.now.return_value = datetime(2013, 5, 24, tzinfo=timezone.utc)
            h, cq = connectors._sigv4('GET', 'examplebucket.s3.amazonaws.com', '/', {'max-keys': '2', 'prefix': 'J'}, 'us-east-1', 'AKIAIOSFODNN7EXAMPLE', 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY')
        self.assertEqual(cq, 'max-keys=2&prefix=J')
        self.assertEqual(h['Authorization'].split('Signature=')[1], '34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7')

    def test_validate_and_secrets(self):
        cfg, sec = connectors.validate('zendesk', {'subdomain': 'acme', 'email': 'a@b.com', 'api_token': 'T', 'frequency': '60', 'people': '2 = Carla\nlixo'}, {}, {})
        self.assertNotIn('api_token', cfg); self.assertEqual(sec, {'api_token': 'T'})
        self.assertEqual((cfg['frequency'], cfg['people_map']), (60, {'2': 'Carla'}))
        cfg2, sec2 = connectors.validate('zendesk', {'subdomain': 'acme', 'email': 'a@b.com', 'api_token': ''}, cfg, sec)
        self.assertEqual(sec2, {'api_token': 'T'})                                 # em branco mantém a credencial
        with self.assertRaises(connectors.ConnectorError): connectors.validate('zendesk', {'subdomain': 'acme', 'email': 'a@b.com'}, {}, {})
        with self.assertRaises(connectors.ConnectorError): connectors.validate('nada', {}, {}, {})
        with self.assertRaises(connectors.ConnectorError): connectors.validate('s3', {'bucket': 'b', 'access_key': 'a', 'secret_key': 's', 'provider': 'ftp'}, {}, {})

def q(sql, *a):
    with server.connect() as c: return c.execute(sql, a).fetchone()

class ServerFlow(Base):
    """Fluxo completo no servidor: salvar conexão → testar → importar → auditoria com o modelo escolhido → sem duplicar."""
    def routes(self):
        return [('GET', '/incremental/tickets/cursor', Resp({'tickets': [{'id': 7, 'status': 'solved', 'subject': 'Pedido', 'assignee_id': 2, 'created_at': '2026-11-20T10:00:00Z', 'updated_at': '2026-11-20T11:00:00Z'}], 'after_cursor': 'C'})),
                ('GET', '/tickets/7/comments', Resp({'comments': [{'author_id': 1, 'public': True, 'plain_body': 'Meu pedido não chegou', 'created_at': '2026-11-20T10:00:00Z'},
                                                                  {'author_id': 2, 'public': True, 'plain_body': 'Olá! Sou a Carla.' + LONG, 'created_at': '2026-11-20T10:02:00Z'}]})),
                ('GET', '/users/show_many', Resp({'users': [{'id': 1, 'name': 'Cliente', 'role': 'end-user'}, {'id': 2, 'name': 'Carla Atendente', 'role': 'agent'}]}))]
    def wait(self, pred, t=10):
        end = time.time() + t
        while time.time() < end:
            if pred(): return True
            time.sleep(0.05)
        return False
    def test_zendesk_end_to_end(self):
        fake = Fake(self.routes())
        with tenancy.use(tenancy.PRINCIPAL), patch.object(connectors, 'HTTP', lambda: fake):
            r = server.connector_save({'provider': 'zendesk', 'name': 'Zendesk', 'subdomain': 'acme', 'email': 'a@acme.com', 'api_token': 'SEGREDO', 'template_id': 'atendimento'})
            with server.connect() as c: row = c.execute('SELECT config,secret FROM integrations WHERE id=?', (r['id'],)).fetchone()
            self.assertNotIn('SEGREDO', row['config']); self.assertNotIn('SEGREDO', row['secret'])   # credencial só criptografada
            prev = server.connector_run(r['id'], False)
            self.assertEqual((prev['found'], prev['sample'][0]['employee']), (1, 'Carla Atendente'))
            with server.connect() as c: self.assertEqual(c.execute("SELECT COUNT(*) FROM ingest_jobs").fetchone()[0], 0)   # teste não importa
            res = server.connector_run(r['id'], True)
            self.assertEqual(res['queued'], 1)
            self.assertTrue(self.wait(lambda: server.job_row(q('SELECT id FROM ingest_jobs')[0])['status'] == 'auditada'))
            job = q('SELECT meeting_id FROM ingest_jobs')
            m, _ = server.stored(job['meeting_id'])
            self.assertEqual((m['analyst'], m['channel'], m.get('templateId')), ('Carla Atendente', 'chat', 'atendimento'))
            again = server.connector_run(r['id'], True)
            self.assertEqual(again['queued'], 0)                                # mesma versão: não reaudita
            ov = server.integrations_overview()
            conn = next(x for x in ov['connections'] if x['id'] == r['id'])
            self.assertNotIn('state', conn['config']); self.assertNotIn('SEGREDO', json.dumps(ov))

    def test_call_audio_transcribed_with_openai(self):
        sid = 'AC' + 'b' * 32
        fake = Fake([('GET', '/Recordings.json', Resp({'recordings': [{'sid': 'RE9', 'call_sid': 'CA9', 'status': 'completed', 'duration': '60'}]})),
                     ('GET', '/Calls/CA9.json', Resp({'direction': 'outbound-api', 'from': '+551100', 'to': '+551199'})),
                     ('GET', '/Recordings/RE9.mp3', Resp(content=b'ID3audio'))])
        with tenancy.use(tenancy.PRINCIPAL), patch.object(connectors, 'HTTP', lambda: fake), \
             patch.object(server.ai, 'transcribe', return_value='Atendente: Olá! Sou a Carla.' + LONG) as tr:
            r = server.connector_save({'provider': 'twilio', 'account_sid': sid, 'auth_token': 'x', 'transcribe': True, 'people': '+551100 = Carla Atendente'})
            res = server.connector_run(r['id'], True)
            self.assertEqual(res['queued'], 1); tr.assert_called_once()
            self.assertTrue(self.wait(lambda: q('SELECT status FROM ingest_jobs')[0] == 'auditada'))
            m, _ = server.stored(q('SELECT meeting_id FROM ingest_jobs')[0])
            self.assertEqual((m['analyst'], m['channel']), ('Carla Atendente', 'call'))

    def test_audio_without_transcription_waits(self):
        sid = 'AC' + 'c' * 32
        fake = Fake([('GET', '/Recordings.json', Resp({'recordings': [{'sid': 'RE1', 'call_sid': 'CA1', 'status': 'completed'}]})),
                     ('GET', '/Calls/CA1.json', Resp({})), ('GET', '/Recordings/RE1.mp3', Resp(content=b'ID3'))])
        with tenancy.use(tenancy.PRINCIPAL), patch.object(connectors, 'HTTP', lambda: fake):
            r = server.connector_save({'provider': 'twilio', 'account_sid': sid, 'auth_token': 'x', 'transcribe': False})
            server.connector_run(r['id'], True)
            self.assertEqual(q('SELECT status FROM ingest_jobs')[0], 'aguardando_transcricao')

    def test_connection_error_is_recorded(self):
        fake = Fake([('GET', '/incremental/tickets/cursor', Resp(status=401))])
        with tenancy.use(tenancy.PRINCIPAL), patch.object(connectors, 'HTTP', lambda: fake):
            r = server.connector_save({'provider': 'zendesk', 'subdomain': 'acme', 'email': 'a@acme.com', 'api_token': 'x'})
            with self.assertRaises(ValueError): server.connector_run(r['id'], False)
            row = q('SELECT status,last_error FROM integrations')
            self.assertEqual(row['status'], 'erro'); self.assertIn('401', row['last_error'])

if __name__ == '__main__': unittest.main()
