"""IA via OpenAI (requisição simulada, sem custo), leitura da equipe e migração dos dados existentes."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ai
import auth
import server
import templates as tpl

class FakeResponse:
    def __init__(self, status, data): self.status_code, self._data, self.ok = status, data, status < 400; self.text = json.dumps(data)
    def json(self): return self._data

class OpenAITests(unittest.TestCase):
    def test_request_uses_strict_schema_fixed_model_and_key_from_env(self):
        answer = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'ok': True})}}], 'id': 'chatcmpl-1'}
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'sk-teste'}), patch('requests.post', return_value=FakeResponse(200, answer)) as post:
            result, rid = ai.ask('sistema', 'TAREFA', 'conteúdo', tpl.audit_schema(tpl.DEFAULTS[0]))
        self.assertEqual((result, rid), ({'ok': True}, 'chatcmpl-1'))
        body = post.call_args.kwargs['json']
        self.assertEqual(body['model'], 'gpt-4.1-mini')
        self.assertTrue(body['response_format']['json_schema']['strict'])
        self.assertEqual(body['messages'][0], {'role': 'system', 'content': 'sistema'})
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer sk-teste')
    def test_fixed_model_falls_back_when_retired(self):
        ok = {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"ok": true}'}}], 'id': 'x'}
        gone = FakeResponse(404, {'error': {'message': 'The model gpt-4.1-mini does not exist'}})
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'sk-teste'}), patch('requests.post', side_effect=[gone, FakeResponse(200, ok)]) as post:
            self.assertEqual(ai.ask('s', 't', 'c', {})[0], {'ok': True})
        self.assertEqual([c.kwargs['json']['model'] for c in post.call_args_list], ['gpt-4.1-mini', 'gpt-5-nano'])
        self.assertNotIn('reasoning_effort', post.call_args_list[0].kwargs['json'])  # GPT-4.1 não usa raciocínio
    def test_errors_are_explained(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'sk-teste'}):
            with patch('requests.post', return_value=FakeResponse(401, {'error': {'message': 'bad key'}})):
                with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'): ai.ask('s', 't', 'c', {})
            with patch('requests.post', return_value=FakeResponse(429, {'error': {'code': 'insufficient_quota'}})):
                with self.assertRaisesRegex(ValueError, 'créditos'): ai.ask('s', 't', 'c', {})
        with patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'): ai.ask('s', 't', 'c', {})

class TeamAndMigrationTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA)); self.p = patch.object(server, 'DB', self.dir / 'db.sqlite'); self.p.start()
        auth.initialize(server.DB)
    def tearDown(self):
        self.p.stop(); shutil.rmtree(self.dir, ignore_errors=True)
    def test_existing_data_gets_default_sector_and_new_analysts_join_it(self):
        server.init_db()  # cria as tabelas (base vazia: não cria setor)
        with server.connect() as c:
            c.execute("DELETE FROM metadata WHERE key='org_ready'")
            c.execute("INSERT INTO members (name,sector_id,title) VALUES ('Ana',NULL,'')")
        server.init_db()  # base antiga com analistas: cria "Geral"
        sec = server.sectors()
        self.assertEqual([s['name'] for s in sec], ['Geral'])
        server.ensure_member('Bruno')
        self.assertEqual({m['name']: m['sector_id'] for m in server.members()}, {'Ana': sec[0]['id'], 'Bruno': sec[0]['id']})
        server.init_db()  # não cria de novo
        self.assertEqual(len(server.sectors()), 1)
    def test_team_report_uses_indicators_and_is_cached(self):
        server.init_db()
        for i, (name, score) in enumerate((('Ana', 9.0), ('Bruno', 4.0))):
            server.save({'id': f'm{i}', 'analyst': name, 'title': 't', 'date': '2026-11-10', 'status': 'Auditada', 'score': score, 'auditedAt': 'x',
                         'criteria': [{'id': 'a', 'name': 'Próximos passos', 'group': 'Disciplina', 'weight': 10, 'score': 2 if score > 5 else 0}]}, '')
            server.ensure_member(name)
        seen = []
        def fake(system, task, content, schema):
            seen.append(json.loads(content)); return {'reading': 'ok', 'priority': 'p', 'groupTraining': [], 'people': [{'name': 'Bruno', 'training': 'treino'}]}, 'r1'
        with patch.object(server, 'ask_ai', side_effect=fake):
            r = server.team_consolidate('all', {'Ana', 'Bruno'}, 'Todas')
            self.assertIsNone(server.team_consolidate('all', {'Ana', 'Bruno'}, 'Todas'))  # nada mudou: não chama a IA de novo
        self.assertEqual((r['reading'], len(seen)), ('ok', 1))
        crit = seen[0]['criterios'][0]
        self.assertEqual((crit['criterio'], crit['pessoas_abaixo_de_1'], seen[0]['nota_equipe']), ('Próximos passos', 1, 6.5))
        self.assertEqual(server.team_reports({'role': 'admin', 'email': 'a@b.c'})['all']['priority'], 'p')

if __name__ == '__main__': unittest.main()
