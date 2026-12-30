import tempfile, unittest, secrets, time
from pathlib import Path
from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app
from unittest.mock import patch
import os
from cryptography.fernet import Fernet
from workspace_mfa import totp

class RemoteRecoveryTests(unittest.TestCase):
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'AUTOHEAL_MFA_KEY':Fernet.generate_key().decode(),'AUTOHEAL_REMOTE_RECOVERY':'1'}):
            app=create_fastapi_app(Path(d)/'db',operator_password='legacy-operator-password',local_web_auth=True,workspace_registration=True)
            origin={'Origin':'https://testserver'}
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as a, TestClient(app,base_url='https://testserver',follow_redirects=False) as b, TestClient(app,base_url='https://testserver') as agent:
                for c in (a,b):
                    n='owner'+secrets.token_hex(4);pw='private-test-password'
                    self.assertEqual(c.post('/workspace/signup',data={'username':n,'password':pw,'confirm':pw,'workspace':n},headers=origin).status_code,303)
                    self.assertEqual(c.post('/login',data={'username':n,'password':pw},headers=origin).status_code,303)
                    secret=c.post('/api/workspace/mfa/start',json={'password':pw},headers=origin).json()['secret']; step=int(time.time())//30
                    self.assertEqual(c.post('/api/workspace/mfa/confirm',json={'password':pw,'code':totp(secret,step)},headers=origin).status_code,200)
                    self.assertEqual(c.post('/login',data={'username':n,'password':pw,'otp':totp(secret,step+1)},headers=origin).status_code,303)
                def post(c,path,data,headers=origin):return c.post('/api/workspace/'+path,json=data,headers=headers)
                s=post(a,'servers',{'name':'owned'}).json()
                key={'Authorization':'Bearer '+s['api_key']}
                p={'server_id':s['id'],'action':'restart'}
                policy={'server_id':s['id'],'enabled':False,'cooldown_seconds':60}
                self.assertEqual(post(b,'recovery/policy',policy).status_code,404)
                self.assertEqual(post(a,'recovery/policy',policy).status_code,200)
                self.assertEqual(post(a,'recovery/jobs',p).status_code,409)
                self.assertEqual(post(a,'recovery/policy',{**policy,'enabled':True,'cooldown_seconds':0}).status_code,200)
                self.assertEqual(post(a,'recovery/jobs',{**p,'command':'shell'}).status_code,400)
                self.assertEqual(post(b,'recovery/jobs',p).status_code,404)
                job=post(a,'recovery/jobs',p)
                self.assertEqual(job.status_code,201,job.text)
                j=job.json()['id']
                self.assertIsNone(post(agent,'recovery/claim',{},key).json()['job'])
                self.assertEqual(post(b,'recovery/jobs/'+j+'/approve',{}).status_code,404)
                self.assertEqual(post(a,'recovery/jobs/'+j+'/approve',{}).status_code,200)
                claim=post(agent,'recovery/claim',{},key).json()['job']
                self.assertEqual(claim['id'],j)
                self.assertIsNone(post(agent,'recovery/claim',{},key).json()['job'])
                report={'id':j,'lease':claim['lease'],'outcome':'succeeded'}
                self.assertEqual(post(agent,'recovery/result',report,key).status_code,200)
                self.assertEqual(post(agent,'recovery/result',report,key).status_code,409)
                j2=post(a,'recovery/jobs',p).json()['id']
                self.assertEqual(post(a,'recovery/jobs/'+j2+'/approve',{}).status_code,200)
                self.assertIsNotNone(post(agent,'recovery/claim',{},key).json()['job'])
                with patch('workspace_recovery.time.time',return_value=time.time()+200):
                    self.assertEqual(post(a,'recovery/jobs',p).status_code,409)
                self.assertEqual(post(a,'servers/'+s['id']+'/revoke',{}).status_code,200)
                self.assertEqual(post(agent,'recovery/claim',{},key).status_code,401)

