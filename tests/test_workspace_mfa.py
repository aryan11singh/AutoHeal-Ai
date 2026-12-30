import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app

class WorkspaceMFATests(unittest.TestCase):
    def test_mfa_enrollment_and_replay(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'AUTOHEAL_MFA_KEY':Fernet.generate_key().decode()}):
            app=create_fastapi_app(Path(d)/'db',operator_password='legacy-operator-password',local_web_auth=True,workspace_registration=True)
            o={'Origin':'https://testserver'}; pw='private-test-password'; creds={'username':'mfaowner','password':pw}
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as c:
                self.assertEqual(c.post('/workspace/signup',data={**creds,'confirm':pw,'workspace':'mfa test'},headers=o).status_code,303)
                self.assertEqual(c.post('/login',data=creds,headers=o).status_code,303)
                r=c.post('/api/workspace/mfa/start',json={'password':pw},headers=o)
                self.assertEqual(r.status_code,200,r.text)
                from workspace_mfa import totp
                secret=r.json()['secret'];step=int(time.time())//30
                self.assertEqual(c.post('/api/workspace/mfa/confirm',json={'password':pw,'code':totp(secret,step)},headers=o).status_code,200)
                self.assertEqual(c.get('/api/workspace/overview').status_code,401)
                self.assertEqual(c.post('/login',data=creds,headers=o).status_code,401)
                self.assertEqual(c.post('/login',data={**creds,'otp':totp(secret,step)},headers=o).status_code,401)
                self.assertEqual(c.post('/login',data={**creds,'otp':totp(secret,step+1)},headers=o).status_code,303)
                self.assertEqual(c.get('/api/workspace/overview').status_code,200)
                self.assertEqual(c.post('/auth/logout',headers=o).status_code,200)
                self.assertEqual(c.post('/login',data={**creds,'otp':totp(secret,step+1)},headers=o).status_code,401)

