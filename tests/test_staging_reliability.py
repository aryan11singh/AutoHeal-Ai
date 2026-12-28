import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import staging_reliability as drill


class StagingReliabilityTests(unittest.TestCase):
    def test_guard_rejects_local_and_wrong_project(self):
        with patch.dict('os.environ', {}, clear=True):
            with self.assertRaises(RuntimeError):
                drill.guard()
        with patch.dict('os.environ', {'GITHUB_ACTIONS': 'true',
                                     'RUNNER_ENVIRONMENT': 'github-hosted',
                                     'GITHUB_RUN_ID': '123',
                                     'COMPOSE_PROJECT_NAME': 'other'}, clear=True):
            with self.assertRaises(RuntimeError):
                drill.guard()

    def test_guard_accepts_matching_disposable_project(self):
        with patch.dict('os.environ', {'GITHUB_ACTIONS': 'true',
                                     'RUNNER_ENVIRONMENT': 'github-hosted',
                                     'GITHUB_RUN_ID': '123',
                                     'COMPOSE_PROJECT_NAME': 'autoheal-ci-123'}, clear=True):
            drill.guard()

    def test_fingerprint_covers_every_table_and_detects_changed_content(self):
        with patch.object(drill, 'pg', return_value=SimpleNamespace(stdout=b'{"id":1}\n')):
            first = drill.fingerprint('autoheal')
        with patch.object(drill, 'pg', return_value=SimpleNamespace(stdout=b'{"id":2}\n')):
            second = drill.fingerprint('autoheal')
        self.assertEqual(set(first), set(drill.TABLES))
        self.assertEqual(first['audit']['rows'], second['audit']['rows'])
        self.assertNotEqual(first['audit']['sha256'], second['audit']['sha256'])

    def test_bounded_load_rejects_http_error(self):
        with patch.object(drill, 'request', return_value=(200, json.dumps({}).encode())):
            result = drill.soak(('operator', 'test'), count=12, concurrency=2)
        self.assertEqual(result['requests'], 12)
        self.assertEqual(result['errors'], 0)
        with patch.object(drill, 'request', return_value=(503, b'')):
            with self.assertRaises(RuntimeError):
                drill.soak(('operator', 'test'), count=2, concurrency=1)
