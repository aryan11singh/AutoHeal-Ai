import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import workspace_agent as a
class RecoveryAgentTests(unittest.TestCase):
    def test_local_recovery_scope(self):
        cid='a'*64; backup='b'*64
        job={'id':'c'*32,'action':'restart','expires':int(time.time())+60,'lease':'d'*43}
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):a.RecoveryPolicy('--privileged',None,Path(d)/'bad.db')
            p=a.RecoveryPolicy(cid,backup,Path(d)/'journal.db')
            with patch.object(p,'eligible',return_value=True),patch.object(p,'running',side_effect=lambda ident:ident==cid,create=True),patch.object(p,'docker',return_value=True) as cmd,patch.object(a,'healthy',side_effect=[False,True]):
                self.assertEqual(p.execute({**job,'command':'shell'},'http://127.0.0.1:8080/health'),'failed')
                self.assertEqual(p.execute({**job,'expires':0},'http://127.0.0.1:8080/health'),'failed')
                self.assertEqual(p.execute(job,'http://127.0.0.1:8080/health'),'rolled_back')
                self.assertEqual([c.args for c in cmd.call_args_list],[('restart',cid),('stop',cid),('start',backup)])
                self.assertEqual(p.execute(job,'http://127.0.0.1:8080/health'),'unknown')


    def test_stopped_primary_cannot_be_started(self):
        with tempfile.TemporaryDirectory() as d:
            p=a.RecoveryPolicy('a'*64,None,Path(d)/'journal.db')
            job={'id':'c'*32,'action':'restart','expires':int(time.time())+60,'lease':'d'*43}
            with patch.object(p,'eligible',return_value=True),patch.object(p,'running',return_value=False,create=True),patch.object(p,'docker',return_value=True) as cmd,patch.object(a,'healthy',return_value=True):
                self.assertEqual(p.execute(job,'http://127.0.0.1:8080/health'),'failed')
                cmd.assert_not_called()
