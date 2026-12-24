import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from storage import Store
from backup_database import snapshot


class ProductionOperationsTests(unittest.TestCase):
    def test_backup_restore_preserves_incident_and_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, backup, restored = (root / name for name in ('live.db', 'backup.db', 'restored.db'))
            app = create_app(source)
            with app.test_client() as client:
                incident = client.post('/api/simulate', json={'scenario': 'cpu'}).get_json()['incident']
            snapshot(source, backup)
            snapshot(backup, restored)
            with create_app(restored).test_client() as client:
                data = client.get('/api/overview').get_json()
                self.assertEqual(data['incidents'][0]['id'], incident['id'])
                self.assertEqual(data['audit'][0]['action'], 'detected')
            with self.assertRaises(FileExistsError):
                snapshot(source, restored)
            self.assertEqual(snapshot(backup, root / 'another.db')['integrity'], 'ok')

    def test_reject_missing_and_unrelated_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / 'missing.db'
            with self.assertRaises(FileNotFoundError):
                snapshot(missing, root / 'backup.db')
            self.assertFalse(missing.exists())
            unrelated = root / 'unrelated.db'
            with closing(sqlite3.connect(unrelated)) as db:
                db.execute('CREATE TABLE unrelated (id INTEGER)')
                db.commit()
            with self.assertRaises(ValueError):
                snapshot(unrelated, root / 'backup.db')
            self.assertFalse((root / 'backup.db').exists())

    def test_readiness_fails_closed_without_leaking_error(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory) / 'live.db', operator_password='operator-test-password')
            client = app.test_client()
            self.assertEqual(client.get('/healthz?ready=1').get_json(), {'status': 'ready'})
            with patch.object(Store, 'connect', side_effect=sqlite3.OperationalError('private database information')):
                self.assertEqual(client.get('/healthz').status_code, 200)
                response = client.get('/healthz?ready=1')
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.get_json(), {'status': 'not_ready'})
                self.assertNotIn('private', response.get_data(as_text=True))
