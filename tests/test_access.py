"""Papéis (administrador × supervisor), setores, equipe, quadro kanban, modelos e exportação em Excel."""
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

def meeting(id, analyst, score=8.0, status='Auditada'):
    return {'id': id, 'analyst': analyst, 'title': 'Reunião ' + id, 'date': '2026-11-0' + id[-1], 'status': status, 'score': score, 'coverage': 100,
            'templateId': 'implantacao', 'templateName': 'Implantação e treinamento', 'summary': 'ok', 'plan': ['Treinar recapitulação'],
            'criteria': [{'id': 'objetivo', 'name': 'Alinhamento de objetivos', 'group': 'Resultado', 'weight': 20, 'score': 2, 'evidence': 'x'}],
            'review': 'Pendente de revisão humana', 'transcript': 'texto'}

class AccessTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=server.DATA))
        self.patches = [patch.object(server, 'DB', self.dir / 'db.sqlite')]
        for p in self.patches: p.start()
        auth.initialize(server.DB); server.init_db()
        auth.create_manager(server.DB, 'admin@empresa.com', 'SenhaDoAdmin1234')
        auth.create_manager(server.DB, 'sup@empresa.com', 'SenhaDoSuper1234', role='supervisor', name='Sara')
        for m in (meeting('m1', 'Ana'), meeting('m2', 'Bruno', 5.0), meeting('m3', 'Carla', None, 'Aguardando IA')):
            server.save(m, ''); server.ensure_member(m['analyst'])
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.admin = self.login('admin@empresa.com', 'SenhaDoAdmin1234'); self.sup = self.login('sup@empresa.com', 'SenhaDoSuper1234')
    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        for p in self.patches: p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
    def login(self, email, pw):
        return 'auditoria_session=' + auth.login(server.DB, email, pw, 'access-' + email)[0]
    def call(self, cookie, path, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        c.request('POST' if body is not None else 'GET', path, body=json.dumps(body) if body is not None else None, headers={'Content-Type': 'application/json', 'Cookie': cookie})
        r = c.getresponse(); raw = r.read()
        return r.status, (json.loads(raw) if r.getheader('Content-Type', '').startswith('application/json') else raw)

    def test_supervisor_sees_only_own_sectors_and_admin_sees_all(self):
        st, sec = self.call(self.admin, '/api/sectors', {'name': 'Implantação', 'supervisors': ['sup@empresa.com']})
        self.assertEqual(st, 200)
        self.call(self.admin, '/api/sectors', {'name': 'Vendas'})
        self.assertEqual(self.call(self.admin, '/api/members/move', {'name': 'Ana', 'sectorId': sec['id']})[0], 200)
        st, d = self.call(self.sup, '/api/data')
        self.assertEqual([m['analyst'] for m in d['meetings']], ['Ana'])
        self.assertEqual([s['name'] for s in d['sectors']], ['Implantação'])
        self.assertNotIn('aiModel', d['configured'])  # detalhes de configuração só para o administrador
        self.assertEqual(len(self.call(self.admin, '/api/data')[1]['meetings']), 3)
        self.assertEqual(self.call(self.sup, '/api/meeting?id=m2')[0], 404)
        # Áreas do administrador ficam bloqueadas para o supervisor.
        for path, body in (('/api/users', None), ('/api/sync', {}), ('/api/templates', {'template': {}}), ('/api/settings/ai', {'model': 'x'})):
            self.assertEqual(self.call(self.sup, path, body)[0], 403, path)

    def test_supervisor_creates_sector_and_moves_team(self):
        st, sec = self.call(self.sup, '/api/sectors', {'name': 'Suporte'})
        self.assertEqual(st, 200)
        self.assertEqual(server.user_sectors('sup@empresa.com'), {sec['id']})  # quem cria ganha acesso
        self.assertEqual(self.call(self.sup, '/api/members/move', {'name': 'Bruno', 'sectorId': sec['id']})[0], 200)  # vindo de "Sem setor"
        self.assertEqual(self.call(self.sup, '/api/members', {'name': 'Diego', 'sectorId': sec['id'], 'title': 'Analista'})[0], 200)
        _, other = self.call(self.admin, '/api/sectors', {'name': 'Financeiro'})
        self.assertEqual(self.call(self.sup, '/api/members/move', {'name': 'Bruno', 'sectorId': other['id']})[0], 403)
        self.call(self.admin, '/api/members/move', {'name': 'Carla', 'sectorId': other['id']})
        self.assertEqual(self.call(self.sup, '/api/members/move', {'name': 'Carla', 'sectorId': sec['id']})[0], 403)
        self.assertEqual(self.call(self.sup, '/api/members/delete', {'name': 'Bruno'})[0], 400)  # tem reuniões
        self.assertEqual(self.call(self.sup, '/api/members/delete', {'name': 'Diego'})[0], 200)

    def test_kanban_stage_rules(self):
        # Etapas automáticas: nota abaixo da média de atenção vai para "Risco e atenção".
        self.assertEqual({m['id']: m['stage'] for m in server.records()}, {'m1': 'auditada', 'm2': 'risco', 'm3': 'fila'})
        self.assertEqual(self.call(self.admin, '/api/settings/attention', {'score': '8,5'})[0], 200)
        self.assertEqual(server.records()[0]['stage'] if server.records()[0]['id'] == 'm1' else 'risco', 'risco')
        self.assertEqual(self.call(self.sup, '/api/settings/attention', {'score': 5})[0], 403)
        self.call(self.admin, '/api/settings/attention', {'score': 6})
        st, m = self.call(self.admin, '/api/meetings/stage', {'id': 'm1', 'stage': 'aprovada'})
        self.assertEqual((st, m['stage'], m['review'], m['reviewedBy']), (200, 'aprovada', 'Revisada', 'admin@empresa.com'))
        self.assertEqual(self.call(self.admin, '/api/meetings/stage', {'id': 'm1', 'stage': 'feedback'})[0], 400)  # exige feedback registrado
        st, m = self.call(self.admin, '/api/meetings/stage', {'id': 'm1', 'stage': 'auditada'})
        self.assertEqual((m['review'], m.get('reviewedBy')), ('Pendente de revisão humana', None))
        self.assertEqual(self.call(self.admin, '/api/meetings/stage', {'id': 'm3', 'stage': 'aprovada'})[0], 400)  # sem auditoria
        self.assertEqual(self.call(self.admin, '/api/meetings/stage', {'id': 'm1', 'stage': 'xyz'})[0], 400)
        self.assertEqual(self.call(self.sup, '/api/meetings/stage', {'id': 'm1', 'stage': 'aprovada'})[0], 404)  # fora do setor

    def test_review_feedback_and_disregarded_score(self):
        st, m = self.call(self.admin, '/api/review', {'id': 'm2'})
        self.assertEqual((m['stage'], m['review']), ('analisada', 'Revisada'))  # revisado pela supervisão
        st, m = self.call(self.admin, '/api/review', {'id': 'm2', 'undo': True})
        self.assertEqual((m['stage'], m['review']), ('risco', 'Pendente de revisão humana'))
        self.assertEqual(self.call(self.admin, '/api/meetings/feedback', {'id': 'm2', 'text': ''})[0], 400)
        st, m = self.call(self.admin, '/api/meetings/feedback', {'id': 'm2', 'text': 'Conversamos sobre próximos passos.', 'action': 'Definir data', 'applied': True})
        self.assertEqual((st, m['stage'], len(m['feedbacks']), m['feedbacks'][0]['by']), (200, 'feedback', 1, 'admin@empresa.com'))
        with patch.object(server, 'consolidate'):
            self.assertEqual(self.call(self.admin, '/api/meetings/disregard', {'id': 'm2', 'reason': 'x'})[0], 400)  # motivo obrigatório
            st, m = self.call(self.admin, '/api/meetings/disregard', {'id': 'm2', 'reason': 'Cliente desrespeitoso com o analista'})
        self.assertEqual((m['stage'], m['status']), ('desconsiderada', 'Desconsiderada'))
        self.assertEqual(self.call(self.admin, '/api/meetings/stage', {'id': 'm2', 'stage': 'aprovada'})[0], 400)
        # Fora das médias e do Excel.
        from openpyxl import load_workbook
        raw = self.call(self.admin, '/api/export', {'ids': ['m1', 'm2', 'm3']})[1]
        self.assertEqual(load_workbook(io.BytesIO(raw))['Resumo']['C5'].value, 1)
        with patch.object(server, 'consolidate'):
            st, m = self.call(self.admin, '/api/meetings/disregard', {'id': 'm2', 'undo': True})
        self.assertEqual((m['status'], m['stage']), ('Auditada', 'feedback'))
        fid = m['feedbacks'][0]['id']
        self.assertEqual(self.call(self.admin, '/api/meetings/feedback/delete', {'id': 'm2', 'feedbackId': fid})[1]['stage'], 'analisada')

    def test_team_order_members_and_sectors(self):
        _, a = self.call(self.admin, '/api/sectors', {'name': 'A'}); _, b = self.call(self.admin, '/api/sectors', {'name': 'B'})
        self.assertEqual(self.call(self.admin, '/api/members/order', {'sectorId': a['id'], 'names': ['Carla', 'Ana', 'Bruno']})[0], 200)
        self.assertEqual([m['name'] for m in server.members() if m['sector_id'] == a['id']], ['Carla', 'Ana', 'Bruno'])
        self.call(self.admin, '/api/sectors/order', {'ids': [b['id'], a['id']]})
        self.assertEqual([s['name'] for s in server.sectors()], ['B', 'A'])
        self.assertEqual(self.call(self.sup, '/api/members/order', {'sectorId': None, 'names': ['Ana']})[0], 403)  # setor de outro gestor

    def test_users_roles_and_last_admin_protection(self):
        st, _ = self.call(self.admin, '/api/sectors', {'name': 'Vendas'})
        sid = server.sectors()[0]['id']
        st, _ = self.call(self.admin, '/api/users', {'email': 'novo@empresa.com', 'name': 'Novo', 'role': 'supervisor', 'password': 'SenhaInicial123', 'confirm': 'SenhaInicial123', 'sectors': [sid]})
        self.assertEqual(st, 200)
        users = {u['email']: u for u in self.call(self.admin, '/api/users')[1]['users']}
        self.assertEqual((users['novo@empresa.com']['sectors'], users['novo@empresa.com']['pending']), ([sid], True))
        self.assertEqual(self.call(self.admin, '/api/users/update', {'email': 'admin@empresa.com', 'role': 'supervisor'})[0], 400)
        self.assertEqual(self.call(self.admin, '/api/users/update', {'email': 'sup@empresa.com', 'active': False})[0], 200)
        self.assertEqual(self.call(self.sup, '/api/data')[0], 401)  # sessão encerrada ao desativar
        with self.assertRaises(ValueError): auth.login(server.DB, 'sup@empresa.com', 'SenhaDoSuper1234', 'x')

    def test_templates_and_sector_template(self):
        st, t = self.call(self.admin, '/api/templates', {'template': {'name': 'Suporte', 'prompt': 'Avalie a empatia.', 'criteria': [{'name': 'Empatia', 'group': 'Atendimento', 'weight': 50}]}})
        self.assertEqual((st, t['id']), (200, 'suporte'))
        _, sec = self.call(self.admin, '/api/sectors', {'name': 'Atendimento', 'templateId': 'suporte'})
        self.call(self.admin, '/api/members/move', {'name': 'Ana', 'sectorId': sec['id']})
        self.assertEqual(server.template_for('Ana')['id'], 'suporte')
        self.assertEqual(server.template_for('Bruno')['id'], 'implantacao')  # sem setor: modelo padrão
        self.assertEqual(self.call(self.admin, '/api/templates/delete', {'id': 'suporte'})[0], 200)
        self.assertEqual(server.template_for('Ana')['id'], 'implantacao')

    def test_excel_export_respects_scope(self):
        from openpyxl import load_workbook
        st, raw = self.call(self.admin, '/api/export', {'ids': ['m1', 'm2', 'm3']})
        self.assertEqual(st, 200)
        wb = load_workbook(io.BytesIO(raw))
        self.assertEqual(wb.sheetnames, ['Resumo', 'Auditorias', 'Critérios', 'Planos de desenvolvimento'])
        self.assertEqual(wb['Auditorias'].max_row, 4)
        self.assertEqual(wb['Resumo']['C5'].value, 2)  # reuniões auditadas
        st, raw = self.call(self.sup, '/api/export', {'ids': ['m1', 'm2', 'm3']})
        self.assertEqual(load_workbook(io.BytesIO(raw))['Auditorias'].max_row, 2)  # só o cabeçalho + linha "sem dados"

    def upload_photo(self, cookie, name, raw):
        c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port)
        c.request('POST', '/api/members/photo', body=raw, headers={'Cookie': cookie, 'X-Member': name, 'Content-Type': 'image/png'})
        r = c.getresponse(); return r.status, json.loads(r.read())

    def test_photo_upload_and_person_excel_with_period(self):
        from PIL import Image
        from openpyxl import load_workbook
        buf = io.BytesIO(); Image.new('RGB', (800, 500), (79, 70, 229)).save(buf, 'JPEG')
        self.assertEqual(self.upload_photo(self.admin, 'Ana', b'nao-e-imagem')[0], 400)
        st, r = self.upload_photo(self.admin, 'Ana', buf.getvalue())
        self.assertEqual(st, 200)
        with Image.open(server.PHOTOS / r['photo']) as img: self.assertEqual(img.size, (400, 400))  # recortada em quadrado
        _, sec = self.call(self.admin, '/api/sectors', {'name': 'Outro'})
        self.call(self.admin, '/api/members/move', {'name': 'Ana', 'sectorId': sec['id']})
        self.assertEqual(self.upload_photo(self.sup, 'Ana', buf.getvalue())[0], 403)  # setor de outro gestor
        self.assertEqual(self.call(self.sup, '/photos/' + r['photo'])[0], 404)
        self.assertEqual(self.call(self.admin, '/photos/' + r['photo'])[0], 200)
        st, raw = self.call(self.admin, '/api/export/analyst', {'name': 'Ana', 'grain': 'day', 'from': '2026-11-01', 'to': '2026-11-30'})
        wb = load_workbook(io.BytesIO(raw))
        self.assertEqual(wb.sheetnames, ['Espelho', 'Reuniões', 'Critérios por reunião'])
        self.assertEqual(len(wb['Espelho']._images), 2)  # foto do analista + logo da marca
        self.assertEqual(wb['Espelho']['C3'].value, 'Ana')
        st, raw = self.call(self.admin, '/api/export/analyst', {'name': 'Ana', 'from': '2027-01-01'})
        self.assertEqual(load_workbook(io.BytesIO(raw))['Reuniões'].max_row, 2)  # período sem reuniões
        self.assertEqual(self.call(self.sup, '/api/export/analyst', {'name': 'Ana'})[0], 404)
        self.call(self.admin, '/api/members/photo/delete', {'name': 'Ana'})
        self.assertFalse((server.PHOTOS / r['photo']).exists())

if __name__ == '__main__': unittest.main()
