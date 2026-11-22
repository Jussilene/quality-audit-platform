import json
import uuid
import unittest
from unittest.mock import patch
import auth
import server

class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.db = server.DATA / ('test-' + uuid.uuid4().hex + '.sqlite')
        auth.initialize(self.db)
        auth.create_manager(self.db, 'gestora@empresa.com', 'UmaSenhaDeTeste123!')
    def tearDown(self): self.db.unlink(missing_ok=True)
    def test_create_list_and_delete(self):
        auth.create_manager(self.db, 'Novo@Empresa.com', 'OutraSenhaForte123')
        self.assertEqual(auth.list_managers(self.db), ['gestora@empresa.com', 'novo@empresa.com'])
        token, _ = auth.login(self.db, 'novo@empresa.com', 'OutraSenhaForte123', 'admin-test')
        with self.assertRaises(ValueError): auth.delete_manager(self.db, 'gestora@empresa.com', 'gestora@empresa.com')
        auth.delete_manager(self.db, 'novo@empresa.com', 'gestora@empresa.com')
        self.assertEqual(auth.list_managers(self.db), ['gestora@empresa.com'])
        self.assertIsNone(auth.current_user(self.db, 'auditoria_session=' + token))
    def test_change_password_requires_current(self):
        with self.assertRaises(ValueError): auth.change_password(self.db, 'gestora@empresa.com', 'errada', 'NovaSenhaForte123')
        auth.change_password(self.db, 'gestora@empresa.com', 'UmaSenhaDeTeste123!', 'NovaSenhaForte123')
        auth.login(self.db, 'gestora@empresa.com', 'NovaSenhaForte123', 'admin-test2')

class DriveSettingsTests(unittest.TestCase):
    def test_folder_id_from_links(self):
        id = '1AbCdEfGhIjKlMnOpQrStUv'
        for value in ('https://drive.google.com/drive/folders/' + id + '?usp=sharing',
                      'https://drive.google.com/drive/u/0/folders/' + id, id):
            self.assertEqual(server.folder_id(value), id)
        with self.assertRaises(ValueError): server.folder_id('pasta auditoria')
    def test_meet_files_pair_into_one_meeting(self):
        base = '2026-10-30_ana.souza-empresa.com.br_ebp-xwif-rof_'
        self.assertEqual(server.meeting_key(base + 'Gravacao.mp4'), server.meeting_key(base + 'Transcricao.txt'))
        self.assertNotEqual(server.meeting_key(base + 'Gravacao.mp4'), server.meeting_key(base.replace('ebp-xwif-rof', 'fjw-ecfp-cdn') + 'Transcricao.txt'))
        self.assertEqual(server.meeting_key('Reunião X (2026-10-20).mp4'), server.meeting_key('Reunião X (2026-10-20) - Transcrição'))
    def test_credentials_validation(self):
        target = server.DATA / ('test-cred-' + uuid.uuid4().hex + '.json')
        try:
            with patch.object(server, 'cred_path', return_value=target):
                with self.assertRaises(ValueError): server.save_credentials('{"type":"authorized_user"}')
                email = server.save_credentials(json.dumps({'type': 'service_account', 'client_email': 'sa@proj.iam.gserviceaccount.com', 'private_key': 'x'}))
                self.assertEqual(email, 'sa@proj.iam.gserviceaccount.com')
                self.assertEqual(server.service_account_email(), email)
        finally: target.unlink(missing_ok=True)

if __name__ == '__main__': unittest.main()
