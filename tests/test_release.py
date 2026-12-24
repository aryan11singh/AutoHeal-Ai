import base64
import tempfile
import unittest
from pathlib import Path
from app import create_app

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.db'
        self.client=create_app(self.path).test_client()
    def tearDown(self): self.tmp.cleanup()
    def test_sandbox_recovery_changes_service_health(self):
        incident=self.client.post('/api/simulate',json={'scenario':'latency'}).get_json()['incident']
        ident=incident['id']
        self.assertEqual(self.client.get(f'/api/lab/{ident}').status_code,503)
        plan=self.client.get(f'/api/incidents/{ident}/plan').get_json()
        self.assertEqual(plan['action'],'restore_dependency')
        self.assertTrue(plan['requires_approval'])
        self.client.post(f'/api/incidents/{ident}/approve')
        attempt=self.client.post(f'/api/incidents/{ident}/rollback-test')
        self.assertEqual(attempt.status_code,200)
        self.assertEqual(attempt.get_json()['status'],'approved')
        self.assertEqual(self.client.get(f'/api/lab/{ident}').status_code,503)
        self.assertEqual(self.client.get('/api/overview').get_json()['audit'][0]['action'],'rolled_back')
        self.assertEqual(self.client.post(f'/api/incidents/{ident}/recover').get_json()['status'],'resolved')
        self.assertEqual(self.client.get(f'/api/lab/{ident}').status_code,200)
        self.assertEqual(create_app(self.path).test_client().get(f'/api/lab/{ident}').status_code,200)
    def test_authenticated_mode_rejects_unauthenticated_private_api(self):
        c=create_app(self.path,operator_password='example-test-password').test_client()
        self.assertEqual(c.get('/healthz').status_code,200)
        self.assertEqual(c.get('/api/overview').status_code,401)
        token=base64.b64encode(b'operator:example-test-password').decode()
        self.assertEqual(c.get('/api/overview',headers={'Authorization':f'Basic {token}'}).status_code,200)
    def test_log_ingestion_is_persistent_and_raw_message_private(self):
        payload={'entries':[{'service':'payments','level':'ERROR','message':'Database timeout private_token=redact'}]}
        self.assertEqual(self.client.post('/api/logs/ingest',json=payload).status_code,201)
        res=create_app(self.path).test_client().get('/api/logs/batches')
        self.assertEqual(res.get_json()['batches'][0]['summary']['total'],1)
        self.assertNotIn('private_token',res.get_data(as_text=True))
        self.assertEqual(self.client.post('/api/logs/ingest',json={'entries':[]}).status_code,400)

if __name__=='__main__': unittest.main()
