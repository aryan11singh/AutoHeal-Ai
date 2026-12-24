import tempfile
import unittest
from pathlib import Path
from app import create_app
from demo import run_demo

class DemoTests(unittest.TestCase):
    def test_repeatable_demo_has_open_and_resolved_incidents(self):
        with tempfile.TemporaryDirectory() as d:
            client=create_app(Path(d)/'demo.db').test_client()
            report=run_demo(client)
            self.assertEqual(report['scenario_count'],4)
            self.assertTrue(report['recovery_verified'])
            self.assertEqual(report['rollback_probe_code'],503)
            self.assertEqual(report['recovered_probe_code'],200)
            self.assertEqual(report['remaining_open'],3)
            self.assertEqual(report['resolved'],1)
            self.assertGreater(report['rising_risk'],report['stable_risk'])
            self.assertEqual(report['ingested_logs'],3)

if __name__=='__main__': unittest.main()
