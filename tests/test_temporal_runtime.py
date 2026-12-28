import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from advanced_runtime import example, predict
from unittest import skipUnless

class TemporalRuntimeTests(unittest.TestCase):
    def test_contract_and_artifact(self):
        from temporal_runtime import verify, encoded_features, ROOT
        report,vocab=verify(ROOT)
        self.assertEqual(report['test_metrics']['recall'],.5641)
        value=example('bert-temporal')
        ids,unknown=encoded_features(value,vocab)
        self.assertEqual(ids.shape,(1,96))
        self.assertEqual(unknown,0)
        for invalid in ([],['raw text'],[{'event':'E1','gap':'3'}],[{'event':'E1','gap':'start','raw':'secret'}],[{'event':'E1','gap':True}],[{'event':'E1','gap':'start'}]*48):
            with self.assertRaises(ValueError):encoded_features(invalid,vocab)
        with tempfile.TemporaryDirectory() as d:
            import shutil
            shutil.copytree(ROOT,Path(d)/'checkpoint')
            root=Path(d)/'checkpoint'
            (root/'vocab.json').write_text('{}',encoding='utf-8')
            with self.assertRaises(RuntimeError):verify(root)
    @skipUnless(os.getenv('AUTOHEAL_TEST_ADVANCED')=='1','Optional CPU models')
    def test_real_temporal_checkpoint(self):
        value=example('bert-temporal')
        result=predict('bert-temporal',{'features':value})
        self.assertGreaterEqual(result['score'],0)
        self.assertLessEqual(result['score'],1)
        self.assertEqual(result['threshold'],.98)
        self.assertEqual(result['flag'],result['score']>=.98)
        from fastapi.testclient import TestClient
        from fastapi_app import create_fastapi_app
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'AUTOHEAL_ADVANCED_INFERENCE':'1'}):
            with TestClient(create_fastapi_app(Path(d)/'db',operator_password='operator-test-password',viewer_password='viewer-test-password')) as c:
                op=('operator','operator-test-password'); viewer=('viewer','viewer-test-password')
                self.assertIn('bert-temporal',c.get('/api/advanced-inference/status',auth=op).json()['models'])
                self.assertEqual(c.post('/api/advanced-inference/bert-temporal',auth=viewer,json={'features':value}).status_code,403)
                r=c.post('/api/advanced-inference/bert-temporal',auth=op,json={'features':value})
                self.assertEqual(r.status_code,200,r.text)
                self.assertTrue(r.json()['advisory_only'])
                self.assertEqual(c.get('/api/advanced-models',auth=op).json()['temporal_candidate']['test_metrics']['recall'],.5641)
