import tempfile
import unittest
from pathlib import Path
from app import create_app
from measured_model import fit_model,predict,select_windows

class MeasuredModelTests(unittest.TestCase):
    def test_training_split_uses_session_and_prediction(self):
        rows=[dict(session=i,label=label,latency_ms=(.5+i*.1 if label==0 else 45+i)) for i in range(1,7) for label in (0,1) for _ in range(3)]
        train,test=select_windows(rows)
        self.assertTrue(set(r['session'] for r in train).isdisjoint(r['session'] for r in test))
        model=fit_model(rows)
        self.assertLess(predict(model,.5),predict(model,50))
        self.assertEqual(model['features'],['log1p(probe_latency_ms)'])
    def test_real_degradation_requires_approval_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            app=create_app(Path(d)/'test.db');c=app.test_client()
            try:
                start=c.post('/api/process-lab/start').get_json()
                slow=c.post('/api/process-lab/degrade').get_json()
                self.assertEqual(slow['state'],'degraded')
                self.assertEqual(slow['pid'],start['pid']);self.assertGreater(slow['probe_latency_ms'],25)
                self.assertEqual(c.post('/api/process-lab/recover').status_code,409)
                self.assertEqual(c.post('/api/process-lab/approve').status_code,200)
                recovered=c.post('/api/process-lab/recover').get_json()
                self.assertEqual(recovered['state'],'healthy');self.assertNotEqual(recovered['pid'],start['pid'])
            finally:app.extensions['process_lab'].close()
if __name__=='__main__':unittest.main()
