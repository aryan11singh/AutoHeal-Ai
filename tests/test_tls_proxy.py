import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from base64 import b64encode

ROOT = Path(__file__).resolve().parents[1]


class TLSProxyTests(unittest.TestCase):
    def test_forwarded_scheme_is_only_trusted_in_explicit_proxy_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            password = 'operator-proxy-test-password'
            headers = {'Authorization':'Basic '+b64encode(('operator:'+password).encode()).decode(),
                       'Origin':'https://localhost','X-Forwarded-Proto':'https'}
            for trust, expected in [('0',403),('1',200)]:
                with patch.dict(os.environ, {'AUTOHEAL_DB':str(Path(directory)/f'{trust}.db'),
                    'AUTOHEAL_PASSWORD':password,'AUTOHEAL_DATABASE_URL':'',
                    'AUTOHEAL_VIEWER_PASSWORD':'','AUTOHEAL_COLLECTOR_PASSWORD':'',
                    'AUTOHEAL_TRUST_TLS_PROXY':trust}):
                    spec = importlib.util.spec_from_file_location('tls_test_wsgi',ROOT/'wsgi.py')
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    with module.app.test_client() as client:
                        response = client.post('/api/simulate',headers=headers,json={'scenario':'cpu'})
                        self.assertEqual(response.status_code,expected)
                        if trust == '1':
                            forged = {**headers, 'Origin':'https://evil.example','X-Forwarded-Host':'evil.example'}
                            response = client.post('/api/simulate',headers=forged,json={'scenario':'cpu'})
                            self.assertEqual(response.status_code,403)
