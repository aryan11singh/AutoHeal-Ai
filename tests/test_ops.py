import base64
import tempfile
import unittest
from pathlib import Path
from app import create_app

def auth(user,pw):return {'Authorization':'Basic '+base64.b64encode(f'{user}:{pw}'.encode()).decode()}

class OpsHardeningTests(unittest.TestCase):
    def setUp(self):self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'ops.db'
    def tearDown(self):self.temp.cleanup()
    def test_viewer_cannot_modify_and_collector_has_scoped_ingestion(self):
        app=create_app(self.path,operator_password='operator-test-pass',viewer_password='viewer-test-pass',collector_password='collector-test-pass');c=app.test_client()
        viewer=auth('viewer','viewer-test-pass');collector=auth('collector','collector-test-pass')
        self.assertEqual(c.get('/api/overview',headers=viewer).get_json()['role'],'viewer')
        self.assertEqual(c.post('/api/simulate',headers=viewer,json={'scenario':'cpu'}).status_code,403)
        self.assertEqual(c.get('/api/overview',headers=collector).status_code,403)
        self.assertEqual(c.post('/api/logs/ingest',headers=collector,json={'entries':[{'service':'api','level':'INFO','message':'ok'}]}).status_code,201)
    def test_idempotency_prevents_duplicate_log_batches(self):
        c=create_app(self.path).test_client();h={'Idempotency-Key':'demo-batch-01'};p={'entries':[{'service':'api','level':'INFO','message':'ok'}]}
        first=c.post('/api/logs/ingest',headers=h,json=p);second=c.post('/api/logs/ingest',headers=h,json=p)
        self.assertEqual(first.status_code,201);self.assertEqual(second.status_code,200);self.assertEqual(first.get_json()['id'],second.get_json()['id'])
        self.assertEqual(len(c.get('/api/logs/batches').get_json()['batches']),1)
        self.assertEqual(c.post('/api/logs/ingest',headers=h,json={'entries':[{'service':'api','level':'WARN','message':'changed'}]}).status_code,409)
    def test_monitoring_excludes_sandbox_data(self):
        c=create_app(self.path).test_client();c.post('/api/simulate',json={'scenario':'cpu'})
        self.assertEqual(c.get('/api/model/health').get_json()['observations'],0)
        for _ in range(20): c.post('/api/analyze',json={'cpu':85,'memory':48,'latency':135,'errors':.4})
        health=c.get('/api/model/health').get_json()
        self.assertEqual(health['observations'],20);self.assertEqual(health['status'],'investigate');self.assertIn('cpu',health['shifted_features'])

if __name__=='__main__':unittest.main()
