import tempfile
import unittest
from pathlib import Path
from app import create_app

class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'test.db'
        self.app = create_app(self.path)
        self.client = self.app.test_client()
    def tearDown(self):
        self.tmp.cleanup()
    def test_dashboard_and_model_report(self):
        with self.client.get('/') as response:
            self.assertEqual(response.status_code, 200)
        data = self.client.get('/api/overview').get_json()
        self.assertEqual(data['model']['name'], 'Isolation Forest')
        self.assertGreater(data['model']['test_samples'], 0)
        self.assertIn('live_host', data)
    def test_normal_and_anomalous_samples(self):
        normal = dict(cpu=30,memory=48,latency=130,errors=0.3)
        extreme = dict(cpu=99,memory=95,latency=3200,errors=22)
        self.assertFalse(self.client.post('/api/analyze',json=normal).get_json()['anomaly'])
        result = self.client.post('/api/analyze',json=extreme).get_json()
        self.assertTrue(result['anomaly'])
        self.assertEqual(result['incident']['status'],'open')
        self.assertEqual(self.client.post('/api/analyze',json={**normal,'cpu':101}).status_code,400)
    def test_approval_recovery_and_audit(self):
        result = self.client.post('/api/simulate',json={'scenario':'latency'}).get_json()
        incident = result['incident']; ident = incident['id']
        self.assertEqual(self.client.post(f'/api/incidents/{ident}/recover').status_code,409)
        self.assertEqual(self.client.post(f'/api/incidents/{ident}/approve').status_code,200)
        recovery = self.client.post(f'/api/incidents/{ident}/recover').get_json()
        self.assertEqual(recovery['status'],'resolved')
        self.assertEqual(recovery['mode'],'simulation')
        self.assertEqual(self.client.post(f'/api/incidents/{ident}/recover').status_code,409)
        restored = create_app(self.path).test_client().get('/api/overview').get_json()
        self.assertEqual(restored['incidents'][0]['status'],'resolved')
        self.assertEqual([x['action'] for x in restored['audit'][:3]], ['recovered','approved','detected'])
    def test_unknown_scenario(self):
        self.assertEqual(self.client.post('/api/simulate',json={'scenario':'run command'}).status_code,400)

if __name__ == '__main__': unittest.main()

