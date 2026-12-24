import tempfile
import unittest
from pathlib import Path
from app import create_app

class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = create_app(Path(self.tmp.name)/'test.db').test_client()
    def tearDown(self): self.tmp.cleanup()
    def test_forecast_recognizes_deteriorating_windows(self):
        stable = [dict(cpu=32,memory=48,latency=135,errors=.4)]*6
        rising = [dict(cpu=30+7*i,memory=48+3*i,latency=140+95*i,errors=.4+.6*i) for i in range(6)]
        calm = self.client.post('/api/forecast',json={'samples':stable}).get_json()
        risk = self.client.post('/api/forecast',json={'samples':rising}).get_json()
        self.assertLess(calm['risk_score'],risk['risk_score'])
        self.assertEqual(risk['horizon_samples'],1)
        self.assertEqual(self.client.post('/api/forecast',json={'samples':stable[:2]}).status_code,400)
        self.assertEqual(self.client.post('/api/forecast',json={'samples':[*stable[:5],{'cpu':-1}]}).status_code,400)
    def test_log_triage_groups_and_does_not_return_raw_messages(self):
        entries = [{'service':'api','level':'ERROR','message':'Database connection timeout secret=never-return','latency_ms':900}, {'service':'api','level':'INFO','message':'Healthy request','latency_ms':100}, {'service':'worker','level':'WARN','message':'Memory limit warning','latency_ms':30}]
        response = self.client.post('/api/logs',json={'entries':entries})
        self.assertEqual(response.status_code,200)
        data=response.get_json()
        self.assertEqual(data['total'],3)
        self.assertEqual(data['services'][0]['service'],'api')
        self.assertEqual(data['services'][0]['errors'],1)
        self.assertEqual(data['services'][0]['error_rate'],50)
        self.assertEqual(data['patterns'][0]['type'],'dependency_timeout')
        self.assertNotIn('never-return',response.get_data(as_text=True))
    def test_logs_reject_malformed(self):
        self.assertEqual(self.client.post('/api/logs',json={'entries':[{'service':'api','level':'BOGUS','message':'x'}]}).status_code,400)
    def test_foreign_origin_cannot_mutate(self):
        result=self.client.post('/api/simulate',json={'scenario':'cpu'},headers={'Origin':'https://example.com'})
        self.assertEqual(result.status_code,403)
        self.assertEqual(self.client.get('/api/overview').get_json()['incidents'],[])

if __name__=='__main__': unittest.main()
