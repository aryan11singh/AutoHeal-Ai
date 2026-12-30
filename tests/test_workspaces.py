import tempfile, unittest
from pathlib import Path
import os
from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app

PW='private-workspace-pass'
ORIGIN={'Origin':'https://testserver'}

class WorkspaceTests(unittest.TestCase):
    def exercise(self, path, url=None):
        app=create_fastapi_app(path, operator_password='legacy-operator-pass', database_url=url, local_web_auth=True, demo_short_viewer_password=True, workspace_registration=True)
        with TestClient(app,base_url='https://testserver',follow_redirects=False) as a, TestClient(app,base_url='https://testserver',follow_redirects=False) as b:
            import secrets
            suffix=secrets.token_hex(4)
            self.assertEqual(a.get('/workspace/signup').status_code,200)
            self.assertEqual(a.get('/api/workspace/overview').status_code,401)
            self.assertEqual(a.get('/api/workspace/intelligence').status_code,401)
            for c,n in [(a,'alpha'+suffix),(b,'beta'+suffix)]:
                form={'username':n,'password':PW,'confirm':PW,'workspace':n}
                self.assertEqual(c.post('/workspace/signup',data={**form,'password':'123456','confirm':'123456'},headers=ORIGIN).status_code,400)
                self.assertEqual(c.post('/workspace/signup',data=form,headers=ORIGIN).status_code,303)
                self.assertEqual(c.post('/login',data={'username':n,'password':PW},headers=ORIGIN).headers['location'],'/workspace/')
                self.assertEqual(c.get('/api/overview').status_code,403)
                self.assertEqual(c.get('/api/workspace/overview').json()['workspace'],n)
                self.assertEqual(c.get('/api/workspace/intelligence').json()['groups'],[])
            def post(c,path,data):return c.post('/api/workspace/'+path,json=data,headers=ORIGIN)
            self.assertEqual(a.post('/api/workspace/servers',json={'name':'bad'},headers={'Origin':'https://evil.example'}).status_code,403)
            self.assertEqual(a.get('/metrics').status_code,403)
            server=post(a,'servers',{'name':'alpha-server'}).json()
            self.assertIn('api_key',server)
            self.assertNotIn('api_key',a.get('/api/workspace/overview').text)
            self.assertEqual(b.get('/api/workspace/overview').json()['servers'],[])
            self.assertEqual(post(b,'servers/'+server['id']+'/revoke',{}).status_code,404)
            logs={'entries':[{'service':'api','level':'ERROR','message':'dependency timeout','latency_ms':500}]}
            self.assertEqual(post(a,'logs',logs).status_code,201)
            self.assertEqual(len(a.get('/api/workspace/overview').json()['logs']),1)
            self.assertEqual(b.get('/api/workspace/overview').json()['logs'],[])
            self.assertEqual(post(a,'simulate',{'scenario':'cpu'}).status_code,201)
            incident=a.get('/api/workspace/overview').json()['incidents'][0]['id']
            investigation='/api/workspace/incidents/'+incident+'/investigation'
            self.assertEqual(b.get(investigation).status_code,404)
            findings=a.get(investigation).json()
            self.assertEqual(findings['investigation']['incident_id'],incident)
            self.assertFalse(findings['postmortem']['verified_resolution'])
            self.assertEqual(a.get('/api/workspace/overview').json()['incidents'][0]['status'],'open')
            self.assertEqual(post(b,'incidents/'+incident+'/approve',{}).status_code,404)
            self.assertEqual(post(a,'incidents/'+incident+'/recover',{}).status_code,409)
            self.assertEqual(post(a,'incidents/'+incident+'/approve',{}).status_code,200)
            self.assertEqual(post(a,'incidents/'+incident+'/recover',{}).status_code,200)
            self.assertTrue(a.get(investigation).json()['postmortem']['verified_resolution'])
            for _ in range(10):self.assertEqual(a.get(investigation).status_code,200)
            self.assertEqual(a.get(investigation).status_code,429)
            self.assertEqual(b.get('/api/workspace/overview').json()['incidents'],[])
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as agent:
                data={'cpu':98.,'memory':97.,'latency':1000.,'errors':10.}
                self.assertEqual(agent.post('/api/workspace/telemetry',json=data).status_code,401)
                key={'Authorization':'Bearer '+server['api_key']}
                self.assertEqual(agent.post('/api/workspace/telemetry',json={**data,'workspace_id':'fake'},headers=key).status_code,400)
                self.assertEqual(agent.post('/api/workspace/telemetry',json=data,headers=key).status_code,201)
                self.assertEqual(b.get('/api/workspace/overview').json()['samples'],[])
                self.assertEqual(len(a.get('/api/workspace/overview').json()['samples']),2)
                self.assertEqual(post(a,'servers/'+server['id']+'/revoke',{}).status_code,200)
                self.assertEqual(agent.post('/api/workspace/telemetry',json=data,headers=key).status_code,401)
            self.assertEqual(a.post('/auth/logout',headers=ORIGIN).status_code,200)
            self.assertEqual(a.get('/api/workspace/overview').status_code,401)
            self.assertEqual(a.post('/login',data={'username':'operator','password':'legacy-operator-pass'},headers=ORIGIN).status_code,303)
            self.assertEqual(a.get('/api/workspace/overview').status_code,403)
    def test_sqlite(self):
        with tempfile.TemporaryDirectory() as d:self.exercise(Path(d)/'db')
    @unittest.skipUnless(os.getenv('AUTOHEAL_TEST_POSTGRES_URL'),'Disposable PostgreSQL unavailable')
    def test_postgres(self):
        self.exercise(Path('unused.db'),os.environ['AUTOHEAL_TEST_POSTGRES_URL'])
