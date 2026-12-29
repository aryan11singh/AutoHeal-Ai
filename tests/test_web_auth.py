import tempfile
import unittest
from pathlib import Path
import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient
from fastapi_app import create_fastapi_app


class WebAuthTests(unittest.TestCase):
    def test_six_character_password_is_loopback_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'db'
            with self.assertRaises(ValueError):
                create_fastapi_app(path,operator_password='aB9xQ2',local_web_auth=True)
            longer=create_fastapi_app(path,operator_password='aB9xQ27',local_web_auth=True,local_short_password=True)
            with TestClient(longer,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as c:
                self.assertEqual(c.get('/api/overview',auth=('operator','aB9xQ27')).status_code,200)
            app=create_fastapi_app(path,operator_password='aB9xQ2',local_web_auth=True,local_short_password=True)
            origin={'Origin':'http://127.0.0.1'}
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000),follow_redirects=False) as c:
                self.assertIn('minlength="6"',c.get('/signup').text)
                self.assertEqual(c.post('/signup',data={'username':'localviewer','password':'qA6x','confirm':'qA6x'},headers=origin).status_code,400)
                self.assertEqual(c.post('/signup',data={'username':'longviewer','password':'qA6xY97','confirm':'qA6xY97'},headers=origin).status_code,303)
                self.assertEqual(c.post('/signup',data={'username':'localviewer','password':'qA6xY9','confirm':'qA6xY9'},headers=origin).status_code,303)
                self.assertEqual(c.post('/login',data={'username':'operator','password':'aB9xQ2'},headers=origin).status_code,303)
                self.assertEqual(c.get('/api/overview').json()['role'],'operator')
                self.assertEqual(c.get('/login',headers={'X-Forwarded-For':'203.0.113.5'}).status_code,403)
            with TestClient(app,base_url='https://127.0.0.1',client=('203.0.113.5',50000),follow_redirects=False) as c:
                self.assertEqual(c.get('/api/overview',auth=('operator','aB9xQ2')).status_code,403)
                self.assertEqual(c.get('/login').status_code,403)
            normal=create_fastapi_app(path,operator_password='private-operator-password',local_web_auth=True)
            with TestClient(normal,base_url='https://testserver',follow_redirects=False) as c:
                self.assertEqual(c.post('/login',data={'username':'localviewer','password':'qA6xY9'},headers={'Origin':'https://testserver'}).status_code,401)

    def test_cloud_proxy_web_auth(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_fastapi_app(Path(folder)/'db', operator_password='private-operator-password', local_web_auth=True, trust_tls_proxy=True)
            with TestClient(app, base_url='http://cloud.example', client=('10.0.0.1', 50000), follow_redirects=False) as c:
                # Internal load balancer probes have no forwarded HTTPS header.
                self.assertEqual(c.get('/healthz').status_code, 200)
                self.assertEqual(c.get('/login').status_code, 403)
                headers = {'X-Forwarded-Proto':'https', 'Origin':'https://cloud.example'}
                self.assertEqual(c.get('/', headers=headers).headers['location'], '/login')
                self.assertEqual(c.get('/react/', headers=headers).headers['location'], '/login')
                self.assertIn('Create an account', c.get('/login', headers=headers).text)
                self.assertIn('minlength="12"', c.get('/signup', headers=headers).text)
                login = c.post('/login', data={'username':'operator','password':'private-operator-password'}, headers=headers)
                self.assertEqual(login.status_code, 303)
                self.assertIn('Secure', login.headers['set-cookie'])
    def test_demo_cloud_short_viewer_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'db'
            with self.assertRaises(ValueError):
                create_fastapi_app(path, operator_password='aB9xQ2', local_web_auth=True, trust_tls_proxy=True, demo_short_viewer_password=True)
            app = create_fastapi_app(path, operator_password='private-operator-password', local_web_auth=True, trust_tls_proxy=True, demo_short_viewer_password=True)
            headers = {'Origin':'https://cloud.example', 'X-Forwarded-Proto':'https'}
            with TestClient(app, base_url='https://cloud.example', follow_redirects=False) as c:
                page = c.get('/signup', headers=headers)
                self.assertEqual(page.text.count('minlength="6"'), 2)
                def signup(password):
                    return c.post('/signup', data={'username':'demoviewer','password':password,'confirm':password}, headers=headers)
                self.assertEqual(signup('aB9xQ').status_code,400)
                self.assertEqual(signup('aB9xQ2').status_code,303)
                self.assertEqual(c.post('/login',data={'username':'demoviewer','password':'aB9xQ2'},headers=headers).status_code,303)
                self.assertEqual(c.get('/api/overview',headers=headers).json()['role'],'viewer')
                self.assertEqual(c.post('/api/simulate',json={'scenario':'cpu'},headers=headers).status_code,403)
                self.assertEqual(c.post('/login',data={'username':'operator','password':'aB9xQ2'},headers=headers).status_code,401)

    def test_local_web_auth(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'db'
            app = create_fastapi_app(path, operator_password='private-operator-password', local_web_auth=True)
            origin = {'Origin': 'https://testserver'}
            with TestClient(app, base_url='https://testserver', follow_redirects=False) as c:
                self.assertEqual(c.get('/react/').headers['location'], '/login')
                self.assertEqual(c.get('/login').status_code, 200)
                self.assertEqual(c.get('/signup').status_code, 200)
                self.assertEqual(c.get('/api/overview').status_code, 401)
                credentials = {'username': 'aryan', 'password': 'private-viewer-password', 'confirm': 'private-viewer-password'}
                self.assertEqual(c.post('/signup', data=credentials).status_code, 403)
                self.assertEqual(c.post('/signup', data={**credentials, 'username': 'operator'}, headers=origin).status_code, 400)
                self.assertEqual(c.post('/signup', data={**credentials, 'role': 'operator'}, headers=origin).status_code, 400)
                self.assertEqual(c.post('/signup', data=credentials, headers=origin).status_code, 303)
                self.assertEqual(c.post('/signup', data=credentials, headers=origin).status_code, 400)
                self.assertEqual(c.post('/login', data={'username':'aryan','password':'wrong'}, headers=origin).status_code, 401)
                login = c.post('/login', data={'username':'aryan','password':credentials['password']}, headers=origin)
                self.assertEqual(login.status_code, 303)
                self.assertIn('HttpOnly', login.headers['set-cookie'])
                self.assertIn('Secure', login.headers['set-cookie'])
                self.assertEqual(c.get('/api/overview').json()['role'], 'viewer')
                self.assertEqual(c.get('/api/overview').json()['auth_mode'], 'web')
                self.assertEqual(c.post('/api/simulate', json={'scenario':'cpu'}, headers=origin).status_code, 403)
                cookie = c.cookies.get('autoheal_web')
                self.assertEqual(c.post('/auth/logout').status_code, 403)
                self.assertEqual(c.post('/auth/logout', headers=origin).status_code, 200)
                c.cookies.set('autoheal_web', cookie)
                self.assertEqual(c.get('/api/overview').status_code, 401)
                c.cookies.clear()
                self.assertEqual(c.post('/login', data={'username':'operator','password':'private-operator-password'}, headers=origin).status_code, 303)
                self.assertEqual(c.get('/api/overview').json()['role'], 'operator')
                self.assertEqual(c.post('/api/simulate', json={'scenario':'cpu'}).status_code, 403)
                self.assertEqual(c.post('/api/simulate', json={'scenario':'cpu'}, headers=origin).status_code, 200)
                self.assertEqual(c.get('/api/overview', auth=('operator','private-operator-password')).status_code, 200)
            with closing(sqlite3.connect(path)) as db:
                salt, digest = db.execute('SELECT salt, password_hash FROM web_users WHERE username=?', ('aryan',)).fetchone()
                self.assertNotIn(credentials['password'], digest)
                self.assertGreaterEqual(len(salt), 32)
            app = create_fastapi_app(path, operator_password='private-operator-password', local_web_auth=True)
            with TestClient(app, base_url='https://testserver', follow_redirects=False) as c:
                self.assertEqual(c.post('/login', data={'username':'aryan','password':credentials['password']}, headers=origin).status_code, 303)
                self.assertEqual(c.get('/api/overview').json()['role'], 'viewer')

if __name__ == '__main__':
    unittest.main()

