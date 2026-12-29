import unittest
from workspace_agent import cloud_endpoint, local_probe_url

class AgentValidation(unittest.TestCase):
    def test_cloud(self):
        self.assertEqual(cloud_endpoint('https://example.test'),'https://example.test/api/workspace/telemetry')
        for value in ('http://example.test','https://user:pass@example.test','https://example.test/path','https://example.test?x=y'):
            with self.assertRaises(ValueError):cloud_endpoint(value)
    def test_probe(self):
        self.assertEqual(local_probe_url('http://127.0.0.1:8080/health'),'http://127.0.0.1:8080/health')
        for value in ('http://example.test','http://169.254.169.254','file:///tmp/file','http://user:pass@localhost/'):
            with self.assertRaises(ValueError):local_probe_url(value)

