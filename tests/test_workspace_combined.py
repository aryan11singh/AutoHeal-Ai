import os, secrets, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app
from workspace_mfa import totp

O={'Origin':'https://testserver'}
PW='private-combined-password'
BASE='/api/workspace/'

class CombinedTests(unittest.TestCase):
    def exercise(self, path, url=None):
        with patch.dict(os.environ,{'AUTOHEAL_MFA_KEY':Fernet.generate_key().decode(),'AUTOHEAL_REMOTE_RECOVERY':'1'}):
            app=create_fastapi_app(path,operator_password='legacy-operator-password',database_url=url,local_web_auth=True,workspace_registration=True)
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as a, TestClient(app,base_url='https://testserver',follow_redirects=False) as b, TestClient(app,base_url='https://testserver',follow_redirects=False) as member, TestClient(app,base_url='https://testserver') as agent:
                suffix=secrets.token_hex(4)
                def signup(c,name):
                    self.assertEqual(c.post('/workspace/signup',data={'username':name,'password':PW,'confirm':PW,'workspace':name},headers=O).status_code,303)
                    self.assertEqual(c.post('/login',data={'username':name,'password':PW},headers=O).status_code,303)
                def post(c,path,data):return c.post(BASE+path,json=data,headers=O)
                signup(a,'a'+suffix);signup(b,'b'+suffix)
                one=post(a,'servers',{'name':'gateway'}).json();two=post(a,'servers',{'name':'worker'}).json()
                def ingest(s,spans):return agent.post(BASE+'traces',json={'spans':spans},headers={'Authorization':'Bearer '+s['api_key']})
                trace='a'*32
                parent={'trace_id':trace,'span_id':'b'*16,'parent_span_id':None,'duration_ms':20,'error':False}
                child={**parent,'span_id':'c'*16,'parent_span_id':'b'*16,'duration_ms':1200,'error':True}
                self.assertEqual(ingest(one,[parent]).status_code,201)
                self.assertEqual(ingest(two,[child]).status_code,201)
                report=a.get(BASE+'operations').json()
                self.assertEqual(report['dependencies'][0]['source'],'gateway')
                self.assertEqual(report['dependencies'][0]['target'],'worker')
                self.assertTrue(report['alerts'])
                self.assertEqual(b.get(BASE+'operations').json()['dependencies'],[])
                self.assertEqual(ingest(one,[child]).status_code,409)
                self.assertEqual(ingest(one,[{**parent,'error':'false'}]).status_code,400)
                self.assertEqual(ingest(one,[parent]).json()['accepted'],0)
                self.assertEqual(post(b,'servers/'+one['id']+'/rotate',{}).status_code,404)
                rotated=post(a,'servers/'+one['id']+'/rotate',{})
                self.assertEqual(rotated.status_code,200,rotated.text)
                self.assertEqual(ingest(one,[parent]).status_code,401)
                self.assertEqual(ingest(rotated.json(),[parent]).status_code,201)
                inv=post(a,'team/invite',{'role':'viewer'}).json()['invite']
                name='member'+suffix
                self.assertEqual(member.post('/workspace/join',data={'username':name,'password':PW,'confirm':PW,'invite':inv},headers=O).status_code,303)
                self.assertEqual(member.post('/login',data={'username':name,'password':PW},headers=O).status_code,303)
                self.assertEqual(post(member,'servers/'+two['id']+'/rotate',{}).status_code,403)
                self.assertEqual(post(member,'security/recovery-codes',{'password':PW}).status_code,403)
                secret=post(member,'mfa/start',{'password':PW}).json()['secret'];step=int(time.time())//30
                self.assertEqual(post(member,'mfa/confirm',{'password':PW,'code':totp(secret,step)}).status_code,200)
                self.assertEqual(member.get(BASE+'overview').status_code,401)
                self.assertEqual(member.post('/login',data={'username':name,'password':PW},headers=O).status_code,401)
                self.assertEqual(member.post('/login',data={'username':name,'password':PW,'otp':totp(secret,step+1)},headers=O).status_code,303)
                self.assertEqual(member.get(BASE+'overview').json()['role'],'viewer')
                self.assertEqual(post(member,'recovery/jobs',{'server_id':two['id'],'action':'restart'}).status_code,403)
                codes=post(member,'security/recovery-codes',{'password':PW}).json()['codes']
                self.assertEqual(len(codes),8)
                newpw='another-private-password'
                data={'username':name,'code':codes[0],'password':newpw,'confirm':newpw}
                self.assertEqual(agent.post('/workspace/recover-account',data=data,headers=O).status_code,200)
                self.assertEqual(member.get(BASE+'overview').status_code,401)
                self.assertEqual(agent.post('/workspace/recover-account',data=data,headers=O).status_code,400)
                self.assertEqual(member.post('/login',data={'username':name,'password':newpw},headers=O).status_code,303)
                self.assertFalse(member.get(BASE+'mfa/status').json()['enabled'])
                self.assertEqual(post(member,'servers/'+two['id']+'/rotate',{}).status_code,403)
    def test_sqlite(self):
        with tempfile.TemporaryDirectory() as d:self.exercise(Path(d)/'db')
    @unittest.skipUnless(os.getenv('AUTOHEAL_TEST_POSTGRES_URL'),'Disposable PostgreSQL unavailable')
    def test_postgres(self):
        self.exercise(Path('unused.db'),os.environ['AUTOHEAL_TEST_POSTGRES_URL'])
