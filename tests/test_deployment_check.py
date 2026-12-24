import tempfile
import unittest
from pathlib import Path
from threading import Thread
from werkzeug.serving import make_server
from app import create_app
from deployment_check import check_stack

class DeploymentCheckTests(unittest.TestCase):
    def test_authenticated_loopback_acceptance(self):
        with tempfile.TemporaryDirectory() as d:
            app=create_app(Path(d)/'test.db',operator_password='operator-test-password',viewer_password='viewer-test-password',collector_password='collector-test-password')
            server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                report=check_stack(f'http://127.0.0.1:{server.server_port}','operator-test-password','viewer-test-password','collector-test-password',expected_db='SQLite',monitoring=False)
                self.assertTrue(report['recovery_verified']);self.assertTrue(report['authorization_verified']);self.assertTrue(report['ingestion_verified']);self.assertEqual(report['database'],'SQLite')
            finally:
                app.extensions['process_lab'].close();server.shutdown();server.server_close();thread.join(timeout=5)
if __name__=='__main__':unittest.main()
