import unittest
from code_repair_lab import CodeRepairLab, candidate_for, run_checks

class CodeRepairTests(unittest.TestCase):
    def test_two_real_fixture_repairs(self):
        for scenario in ('empty-average','null-name'):
            lab=CodeRepairLab()
            proposed=lab.start(scenario)
            self.assertFalse(proposed['baseline_tests']['passed'])
            self.assertTrue(proposed['candidate_tests']['passed'])
            self.assertIn('candidate.py',proposed['diff'])
            with self.assertRaises(ValueError):lab.action('apply')
            lab.action('approve')
            failed=lab.action('rollback-test')
            self.assertFalse(failed['last_validation']['passed'])
            self.assertEqual(failed['source'],proposed['original'])
            healed=lab.action('apply')
            self.assertEqual(healed['state'],'recovered')
            self.assertTrue(healed['last_validation']['passed'])
            self.assertEqual(healed['source'],candidate_for(scenario))
    def test_arbitrary_source_and_unknown_scenario_rejected(self):
        with self.assertRaises(ValueError):run_checks('null-name','import os')
        with self.assertRaises(ValueError):CodeRepairLab().start('unknown')

    def test_http_repair_approval_and_viewer_restriction(self):
        import tempfile
        from pathlib import Path
        from base64 import b64encode
        from app import create_app
        def credentials(role):
            return {'Authorization':'Basic '+b64encode((role+':'+role+'-test-password').encode()).decode()}
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(Path(directory)/'repair.db',operator_password='operator-test-password',viewer_password='viewer-test-password')
            client=app.test_client()
            op=credentials('operator');viewer=credentials('viewer')
            self.assertEqual(client.post('/api/code-repair/start',json={'scenario':'empty-average'},headers=viewer).status_code,403)
            start=client.post('/api/code-repair/start',json={'scenario':'empty-average'},headers=op)
            self.assertEqual(start.status_code,200)
            self.assertEqual(client.post('/api/code-repair/apply',headers=op).status_code,409)
            self.assertEqual(client.post('/api/code-repair/approve',headers=op).status_code,200)
            self.assertEqual(client.post('/api/code-repair/rollback-test',headers=op).get_json()['state'],'approved')
            self.assertEqual(client.post('/api/code-repair/apply',headers=op).get_json()['state'],'recovered')
            self.assertEqual(client.get('/api/code-repair',headers=viewer).get_json()['state'],'recovered')
