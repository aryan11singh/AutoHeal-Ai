import tempfile
import unittest
from pathlib import Path
from app import create_app

class ProcessLabTests(unittest.TestCase):
    def test_real_owned_child_crash_approval_restart(self):
        with tempfile.TemporaryDirectory() as d:
            app=create_app(Path(d)/'test.db');client=app.test_client()
            try:
                start=client.post('/api/process-lab/start').get_json()
                self.assertEqual(start['state'],'healthy')
                self.assertGreater(start['pid'],0);self.assertGreater(start['rss_bytes'],0)
                crash=client.post('/api/process-lab/crash').get_json()
                self.assertEqual(crash['state'],'failed');self.assertEqual(crash['exit_code'],42)
                self.assertEqual(client.post('/api/process-lab/recover').status_code,409)
                self.assertEqual(client.post('/api/process-lab/approve').get_json()['state'],'approved')
                recovered=client.post('/api/process-lab/recover').get_json()
                self.assertEqual(recovered['state'],'healthy');self.assertNotEqual(recovered['pid'],start['pid'])
                self.assertTrue(recovered['probe_ok'])
                events=client.get('/api/process-lab/events').get_json()['events']
                self.assertEqual([e['action'] for e in events[:4]],['recover','approve','crash','start'])
                metrics=client.get('/metrics').get_data(as_text=True)
                self.assertIn('autoheal_process_lab_up 1',metrics)
                self.assertEqual(client.post('/api/process-lab/stop').get_json()['state'],'stopped')
            finally: app.extensions['process_lab'].close()
    def test_requires_operator_and_rejects_arbitrary_action(self):
        import base64
        with tempfile.TemporaryDirectory() as d:
            app=create_app(Path(d)/'test.db',operator_password='operator-test-pass',viewer_password='viewer-test-pass');c=app.test_client()
            try:
                auth={'Authorization':'Basic '+base64.b64encode(b'viewer:viewer-test-pass').decode()}
                self.assertEqual(c.post('/api/process-lab/start',headers=auth).status_code,403)
                op={'Authorization':'Basic '+base64.b64encode(b'operator:operator-test-pass').decode()}
                self.assertEqual(c.post('/api/process-lab/kill-any-pid',headers=op).status_code,400)
            finally: app.extensions['process_lab'].close()

if __name__=='__main__': unittest.main()
