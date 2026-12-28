import base64
import importlib.util
import json
import tempfile
import time
import unittest
from pathlib import Path

HAS_FASTAPI=bool(importlib.util.find_spec('fastapi') and importlib.util.find_spec('httpx'))
@unittest.skipUnless(HAS_FASTAPI,'Native FastAPI dependencies not installed')
class NativeAPITests(unittest.TestCase):
    def test_native_security_and_workflows(self):
        from fastapi.testclient import TestClient
        from fastapi_app import create_fastapi_app
        def advisor(_):return 'Inspect the evidence. No change applied.'
        from code_repair_lab import candidate_for
        advisor.propose=lambda _:candidate_for('empty-average')
        with tempfile.TemporaryDirectory() as d:
            app=create_fastapi_app(Path(d)/'db',operator_password='operator-test-password',viewer_password='viewer-test-password',collector_password='collector-test-password',advisor=advisor)
            with TestClient(app) as c:
                op=('operator','operator-test-password');viewer=('viewer','viewer-test-password');collector=('collector','collector-test-password')
                self.assertEqual(c.get('/healthz?ready=1').json()['status'],'ready')
                self.assertEqual(c.get('/api/overview').status_code,401)
                self.assertEqual(c.get('/api/overview',auth=viewer).json()['role'],'viewer')
                self.assertEqual(c.post('/api/simulate',auth=viewer,json={'scenario':'cpu'}).status_code,403)
                self.assertEqual(c.get('/api/overview',auth=collector).status_code,403)
                self.assertEqual(c.post('/api/simulate',auth=op,json={'scenario':'cpu'},headers={'Origin':'https://evil.invalid'}).status_code,403)
                self.assertEqual(c.post('/api/simulate',auth=op,content=b' '*66000,headers={'content-type':'application/json'}).status_code,413)
                self.assertEqual(c.post('/api/analyze',auth=op,json={'cpu':True}).status_code,400)
                r=c.post('/api/simulate',auth=op,json={'scenario':'latency'})
                self.assertEqual(r.status_code,200,r.text)
                ident=r.json()['incident']['id']
                self.assertEqual(c.get(f'/api/incidents/{ident}/plan',auth=op).status_code,200)
                self.assertEqual(c.post('/api/assistant',auth=op,json={'topic':'incident','incident_id':ident}).status_code,200)
                self.assertEqual(c.post(f'/api/incidents/{ident}/recover',auth=op).status_code,409)
                self.assertEqual(c.post(f'/api/incidents/{ident}/approve',auth=op).status_code,200)
                self.assertEqual(c.post(f'/api/incidents/{ident}/rollback-test',auth=op).json()['status'],'approved')
                self.assertEqual(c.post(f'/api/incidents/{ident}/recover',auth=op).json()['status'],'resolved')
                self.assertEqual(c.post('/api/code-repair/llm-start',auth=op,json={'scenario':'empty-average'}).json()['proposal_source'],'local-llm-validated')
                self.assertEqual(c.post('/api/code-repair/apply',auth=op).status_code,409)
                self.assertEqual(c.post('/api/code-repair/approve',auth=op).status_code,200)
                self.assertEqual(c.post('/api/code-repair/apply',auth=op).json()['state'],'recovered')
                self.assertEqual(c.post('/api/process-lab/start',auth=op).status_code,200)
                self.assertEqual(c.post('/api/process-lab/crash',auth=op).status_code,200)
                self.assertEqual(c.post('/api/process-lab/approve',auth=op).status_code,200)
                self.assertEqual(c.post('/api/process-lab/recover',auth=op).status_code,200)
                self.assertEqual(c.post('/api/process-lab/stop',auth=op).status_code,200)
                logs={'entries':[{'service':'api','level':'ERROR','message':'timeout'}]}
                first=c.post('/api/logs/ingest',auth=collector,json=logs,headers={'Idempotency-Key':'native-test'})
                self.assertEqual(first.status_code,201,first.text)
                self.assertTrue(c.post('/api/logs/ingest',auth=collector,json=logs,headers={'Idempotency-Key':'native-test'}).json()['duplicate'])
                self.assertEqual(c.get('/api/advanced-models',auth=viewer).status_code,200)
                self.assertEqual(c.get('/api/advanced-inference/xgboost/example',auth=viewer).status_code,200)
                self.assertEqual(c.get('/metrics',auth=viewer).status_code,200)
                self.assertIn('nosniff',c.get('/api/overview',auth=viewer).headers['x-content-type-options'])
                schema=c.get('/openapi.json',auth=op).json()
                self.assertIn('/api/incidents/{ident}/plan',schema['paths'])
                self.assertEqual(c.get('/react/',auth=op).status_code,200 if (Path(__file__).resolve().parents[1]/'static/react/index.html').exists() else 503)
    def test_native_oidc_signed_session_role_and_origin(self):
        if not importlib.util.find_spec('authlib'):self.skipTest('Authlib not installed')
        from fastapi.testclient import TestClient
        from fastapi_app import create_fastapi_app
        from itsdangerous import TimestampSigner
        secret='local-test-secret-not-production-123456'
        config={'issuer':'https://identity.invalid/realms/autoheal','client_id':'autoheal','client_secret':'disposable-test-client-secret-long','redirect_uri':'https://testserver/auth/callback','session_secret':secret}
        with tempfile.TemporaryDirectory() as d:
            app=create_fastapi_app(Path(d)/'db',operator_password='operator-test-password',collector_password='collector-test-password',oidc_config=config)
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as c:
                self.assertEqual(c.get('/').status_code,302)
                self.assertEqual(c.get('/api/overview',auth=('operator','operator-test-password')).status_code,401)
                cookie=TimestampSigner(secret).sign(base64.b64encode(json.dumps({'autoheal_role':'operator','autoheal_expiry':time.time()+300}).encode())).decode()
                c.cookies.set('autoheal_session',cookie,domain='testserver.local',path='/')
                self.assertEqual(c.get('/api/overview').json()['role'],'operator')
                self.assertEqual(c.post('/api/simulate',json={'scenario':'cpu'}).status_code,403)
                self.assertEqual(c.post('/api/simulate',json={'scenario':'cpu'},headers={'Origin':'https://testserver'}).status_code,200)
                logout=c.post('/auth/logout',headers={'Origin':'https://testserver'})
                self.assertEqual(logout.status_code,200)
                self.assertIn('autoheal_session=',logout.headers.get('set-cookie',''))
                self.assertEqual(c.get('/api/overview').status_code,401)
