import tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app
class TeamTests(unittest.TestCase):
    def test_invite_revoke_and_readonly(self):
        with tempfile.TemporaryDirectory() as d:
            app=create_fastapi_app(Path(d)/'db',operator_password='legacy-operator-password',local_web_auth=True,workspace_registration=True)
            o={'Origin':'https://testserver'};pw='private-test-password'
            with TestClient(app,base_url='https://testserver',follow_redirects=False) as a, TestClient(app,base_url='https://testserver',follow_redirects=False) as b:
                a.post('/workspace/signup',data={'username':'ownerteam','password':pw,'confirm':pw,'workspace':'Team1'},headers=o)
                a.post('/login',data={'username':'ownerteam','password':pw},headers=o)
                inv=a.post('/api/workspace/team/invite',json={'role':'viewer'},headers=o)
                self.assertEqual(inv.status_code,201,inv.text)
                data={'username':'newmember','password':pw,'confirm':pw,'invite':inv.json()['invite']}
                self.assertEqual(b.post('/workspace/join',data=data,headers=o).status_code,303)
                self.assertEqual(b.post('/workspace/join',data={**data,'username':'othermember'},headers=o).status_code,400)
                self.assertEqual(b.post('/login',data={'username':'newmember','password':pw},headers=o).status_code,303)
                self.assertEqual(b.get('/api/workspace/overview').json()['workspace'],'Team1')
                self.assertEqual(b.post('/api/workspace/servers',json={'name':'bad'},headers=o).status_code,403)
                disabled=create_fastapi_app(Path(d)/'db',operator_password='legacy-operator-password',local_web_auth=True,workspace_registration=False)
                with TestClient(disabled,base_url='https://testserver',follow_redirects=False) as legacy:
                    self.assertEqual(legacy.post('/login',data={'username':'newmember','password':pw},headers=o).status_code,401)
                self.assertEqual(a.post('/api/workspace/team/revoke',json={'username':'newmember'},headers=o).status_code,200)
                self.assertEqual(b.get('/api/workspace/overview').status_code,401)

