import tempfile
import importlib.util
import unittest
from pathlib import Path
HAS_FASTAPI=bool(importlib.util.find_spec('fastapi') and importlib.util.find_spec('httpx'))
if HAS_FASTAPI:
    from fastapi.testclient import TestClient
    from fastapi_app import create_fastapi_app

@unittest.skipUnless(HAS_FASTAPI,'Native FastAPI dependencies not installed')
class SecurityHardeningTests(unittest.TestCase):
    def test_strict_json_and_headers(self):
        with tempfile.TemporaryDirectory() as d,TestClient(create_fastapi_app(Path(d)/'db',operator_password='operator-test-password'),base_url='https://testserver') as c:
            op=('operator','operator-test-password')
            hdr={'Content-Type':'application/json'}
            for raw in (b'{"scenario":"cpu","scenario":"latency"}',b'{"scenario":"cpu","x":NaN}',b'{"scenario":"cpu","x":1e999}',b'{"scenario":"cpu","x":"\\ud800"}',b'{"scenario":',b'[]',b'{"scenario":"cpu","x":'+b'['*35+b'0'+b']'*35+b'}'):
                with self.subTest(raw=raw):self.assertEqual(c.post('/api/simulate',headers=hdr,content=raw,auth=op).status_code,400)
            self.assertEqual(c.post('/api/simulate',headers={'Content-Type':'text/plain'},content='{}',auth=op).status_code,415)
            self.assertEqual(c.get('/api/overview',auth=op).json()['incidents'],[])
            resp=c.get('/healthz');self.assertIn('max-age=',resp.headers['strict-transport-security']);self.assertIn('camera=()',resp.headers['permissions-policy'])
            self.assertEqual(c.post('/api/simulate',auth=op,json={'scenario':'cpu'}).status_code,200)
    def test_failed_auth_throttle_ignores_forwarded_identity(self):
        with tempfile.TemporaryDirectory() as d,TestClient(create_fastapi_app(Path(d)/'db',operator_password='operator-test-password')) as c:
            for i in range(10):self.assertEqual(c.get('/api/overview',auth=('operator','bad'),headers={'X-Forwarded-For':f'192.0.2.{i+1}'}).status_code,401)
            r=c.get('/api/overview',auth=('operator','operator-test-password'),headers={'X-Forwarded-For':'198.51.100.1'})
            self.assertEqual(r.status_code,429);self.assertGreater(int(r.headers['retry-after']),0);self.assertEqual(r.headers['cache-control'],'no-store')
            self.assertEqual(c.get('/healthz').status_code,200)
    def test_expensive_api_throttle(self):
        with tempfile.TemporaryDirectory() as d,TestClient(create_fastapi_app(Path(d)/'db',operator_password='operator-test-password')) as c:
            op=('operator','operator-test-password')
            for _ in range(30):self.assertEqual(c.post('/api/assistant',auth=op,json={'topic':'overview'}).status_code,503)
            self.assertEqual(c.post('/api/assistant',auth=op,json={'topic':'overview'}).status_code,429)
            self.assertEqual(c.get('/api/overview',auth=op).status_code,200)
    def test_invalid_length_and_http_headers(self):
        with tempfile.TemporaryDirectory() as d,TestClient(create_fastapi_app(Path(d)/'db',operator_password='operator-test-password')) as c:
            op=('operator','operator-test-password')
            for raw in ('-1','1,1','garbage'):
                self.assertEqual(c.post('/api/simulate',auth=op,headers={'Content-Length':raw,'Content-Type':'application/json'},content=b'{}').status_code,400)
            self.assertEqual(c.post('/api/simulate',auth=op,headers=[('Content-Length','2'),('Content-Length','2'),('Content-Type','application/json')],content=b'{}').status_code,400)
            self.assertNotIn('strict-transport-security',c.get('/healthz').headers)
            self.assertEqual(c.get('/api/overview',auth=op).json()['incidents'],[])
    def test_oidc_flow_throttle(self):
        from unittest.mock import patch
        from starlette.responses import RedirectResponse
        def stub(app,config):
            @app.get('/auth/login')
            async def login():return RedirectResponse('https://identity.invalid/')
        config={'session_secret':'security-test-secret-not-production-1234'}
        with tempfile.TemporaryDirectory() as d,patch('fastapi_app.configure_native_oidc',stub),TestClient(create_fastapi_app(Path(d)/'db',oidc_config=config),follow_redirects=False) as c:
            for _ in range(20):self.assertEqual(c.get('/auth/login').status_code,307)
            self.assertEqual(c.get('/auth/login').status_code,429)
            self.assertEqual(c.get('/healthz').status_code,200)
    def test_bounded_limiter_expiration(self):
        from security_controls import WindowLimiter
        tick=[0];limiter=WindowLimiter(2,10,max_clients=2,clock=lambda:tick[0])
        self.assertIsNone(limiter.hit('a'));self.assertIsNone(limiter.hit('a'));self.assertEqual(limiter.hit('a'),10)
        self.assertIsNone(limiter.hit('b'));self.assertIsNotNone(limiter.hit('c'))
        tick[0]=11;self.assertIsNone(limiter.hit('c'));self.assertIsNone(limiter.hit('a'))
