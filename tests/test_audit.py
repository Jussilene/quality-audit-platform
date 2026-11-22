import unittest
import server
import templates as tpl

T = tpl.DEFAULTS[0]

class AuditTests(unittest.TestCase):
    def make(self):
        return {'criteria': [{'id': c['id'], 'score': 2, 'evidence': 'Praticamos juntos.'} for c in T['criteria']]}
    def test_weighted_score_and_missing_evidence(self):
        r = self.make(); r['criteria'][0]['score'] = 0
        self.assertEqual(server.finalize(r, 'Praticamos juntos.', T)['score'], 8)
    def test_invented_evidence_is_excluded(self):
        r = self.make(); r['criteria'][0]['evidence'] = 'Inventado'
        result = server.finalize(r, 'Praticamos juntos.', T)
        self.assertEqual(result['coverage'], 80)
        self.assertEqual(result['score'], 10)
        self.assertIsNone(result['criteria'][0]['score'])
    def test_no_evidence_no_score(self):
        result = server.finalize(self.make(), 'Outro conteúdo', T)
        self.assertIsNone(result['score'])
        self.assertEqual(result['coverage'], 0)
    def test_missing_and_duplicate_criteria_become_not_evaluated(self):
        r = self.make(); r['criteria'][1]['id'] = r['criteria'][0]['id']  # duplicado: vale o primeiro
        result = server.finalize(r, 'Praticamos juntos.', T)
        self.assertEqual([x['id'] for x in result['criteria']], [c['id'] for c in T['criteria']])
        self.assertIsNone(result['criteria'][1]['score'])
        self.assertEqual((result['templateId'], result['criteria'][0]['name']), ('implantacao', 'Alinhamento de objetivos'))
    def test_invalid_score_rejected(self):
        r = self.make(); r['criteria'][0]['score'] = 5
        with self.assertRaises(ValueError): server.finalize(r, 'Praticamos juntos.', T)

class TemplateTests(unittest.TestCase):
    def test_validate_normalizes_ids_and_weights(self):
        t = tpl.validate({'name': 'Suporte técnico', 'types': ['Chamado', ' '], 'criteria': [{'name': 'Empatia', 'weight': '30'}, {'name': 'Empatia', 'weight': 20}, {'name': ''}]})
        self.assertEqual(t['id'], 'suporte-tecnico')
        self.assertEqual([c['id'] for c in t['criteria']], ['empatia', 'empatia-2'])
        self.assertEqual(t['types'], ['Chamado'])
        with self.assertRaises(ValueError): tpl.validate({'name': 'Vazio', 'criteria': []})
        with self.assertRaises(ValueError): tpl.validate({'name': 'X', 'criteria': [{'name': 'a', 'weight': 0}]})
    def test_prompt_contains_client_instructions_and_schema_limits_ids(self):
        t = dict(T, prompt='Avalie com foco no cliente final.')
        system = tpl.system_prompt(t, 'Somos uma empresa de software.')
        self.assertIn('Avalie com foco no cliente final.', system)
        self.assertIn('Somos uma empresa de software.', system)
        schema = tpl.audit_schema(t)
        self.assertEqual(schema['properties']['type']['enum'], T['types'])
        self.assertEqual(schema['properties']['criteria']['items']['properties']['id']['enum'], [c['id'] for c in T['criteria']])

if __name__ == '__main__': unittest.main()
