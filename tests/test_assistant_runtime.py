import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from base64 import b64encode
from app import create_app
from advisor import local_advisor
from advanced_runtime import verify, ROOT, matrix, example, predict

def creds(role):
    return {'Authorization':'Basic '+b64encode((role+':'+role+'-test-password').encode()).decode()}

class AssistantTests(unittest.TestCase):
    def test_advisor_context_and_no_state_changes(self):
        seen=[]
        def advisor(context):
            seen.append(context)
            return 'Inspect evidence; do not apply a fix.'
        with tempfile.TemporaryDirectory() as d:
            c=create_app(Path(d)/'db',operator_password='operator-test-password',viewer_password='viewer-test-password',advisor=advisor).test_client()
            op=creds('operator');viewer=creds('viewer')
            self.assertEqual(c.post('/api/assistant',json={'topic':'overview'},headers=viewer).status_code,403)
            self.assertEqual(c.post('/api/assistant',json={'topic':'overview'},headers=op).status_code,200)
            self.assertEqual(c.post('/api/assistant',json={'topic':'overview','raw_logs':'secret'},headers=op).status_code,400)
            self.assertEqual(c.post('/api/assistant',json={'topic':'incident','incident_id':True},headers=op).status_code,400)
            i=c.post('/api/simulate',json={'scenario':'latency'},headers=op).json['incident']['id']
            self.assertEqual(c.post('/api/assistant',json={'topic':'incident','incident_id':i},headers=op).status_code,200)
            self.assertEqual(c.get('/api/overview',headers=op).json['incidents'][0]['status'],'open')
            self.assertEqual(c.post('/api/assistant',json={'topic':'repair'},headers=op).status_code,409)
            c.post('/api/code-repair/start',json={'scenario':'empty-average'},headers=op)
            r=c.post('/api/assistant',json={'topic':'repair'},headers=op)
            self.assertEqual(r.status_code,200);self.assertTrue(r.json['requires_approval'])
            self.assertEqual(c.get('/api/code-repair',headers=op).json['state'],'proposed')
            self.assertEqual([x['topic'] for x in seen],['overview','incident','repair'])
    def test_advisor_private_endpoint_and_protocol(self):
        with self.assertRaises(ValueError):local_advisor('model','http://evil.invalid/api/chat')
        with patch('advisor.build_opener') as opener:
            body=opener.return_value.open.return_value.__enter__.return_value
            body.read.return_value=json.dumps({'done':True,'message':{'content':'Read-only advice'}}).encode()
            a=local_advisor('qwen2.5:0.5b-instruct','http://ollama:11434/api/chat')
            self.assertEqual(a({'topic':'overview'}),'Read-only advice')
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,'http://ollama:11434/api/chat')
            self.assertNotIn('tools',json.loads(req.data))
            body.read.return_value=b'{"done":false,"message":{"content":"partial"}}'
            with self.assertRaises(ValueError):a({})
    def test_structured_repair_intent(self):
        from code_repair_lab import FIXTURES, candidate_for, CodeRepairLab
        a=local_advisor('qwen2.5:0.5b-instruct')
        with patch('advisor.build_opener') as opener:
            body=opener.return_value.open.return_value.__enter__.return_value
            def respond(data):
                body.read.return_value=json.dumps({'done':True,'message':{'content':json.dumps(data)}}).encode()
            for name,guard in [('empty-average','empty-input'),('null-name','missing-value')]:
                respond({'guard':guard})
                self.assertEqual(a.propose(FIXTURES[name]),candidate_for(name))
            respond({'guard':'missing-value'})
            with self.assertRaises(ValueError):CodeRepairLab().start('empty-average',proposed_source=a.propose(FIXTURES['empty-average']))
            respond({'guard':'empty-input','source':'import os'})
            with self.assertRaises(ValueError):a.propose(FIXTURES['empty-average'])
            respond({'guard':'arbitrary-command'})
            with self.assertRaises(ValueError):a.propose(FIXTURES['empty-average'])
    def test_llm_patch_strict_policy_and_approval(self):
        from code_repair_lab import candidate_for
        def advisor(_):return 'Advice'
        advisor.propose=lambda _: 'import os'
        with tempfile.TemporaryDirectory() as d:
            c=create_app(Path(d)/'db',advisor=advisor).test_client()
            self.assertEqual(c.post('/api/code-repair/llm-start',json={'scenario':'empty-average'}).status_code,422)
            self.assertEqual(c.get('/api/code-repair').json['state'],'idle')
            advisor.propose=lambda _: candidate_for('empty-average')
            r=c.post('/api/code-repair/llm-start',json={'scenario':'empty-average'})
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json['proposal_source'],'local-llm-validated')
            self.assertEqual(c.post('/api/code-repair/apply').status_code,409)
            self.assertEqual(c.post('/api/code-repair/approve').status_code,200)
            self.assertEqual(c.post('/api/code-repair/apply').json['state'],'recovered')
    def test_disabled_and_failed_assistant(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db'
            c=create_app(path).test_client()
            self.assertEqual(c.post('/api/assistant',json={'topic':'overview'}).status_code,503)
            def broken(_):raise RuntimeError('private error')
            c=create_app(path,advisor=broken).test_client()
            r=c.post('/api/assistant',json={'topic':'overview'})
            self.assertEqual(r.status_code,502);self.assertNotIn('private error',r.get_data(as_text=True))

class RuntimeTests(unittest.TestCase):
    def test_integrity_and_input_validation(self):
        self.assertEqual(len(verify(ROOT)),4)
        with self.assertRaises(ValueError):matrix([[True]],1,1,0,1)
        with self.assertRaises(ValueError):matrix([[float('inf')]],1,1,0,1)
        with self.assertRaises(ValueError):predict('bert',{'features':['raw log message']})
        self.assertEqual(len(example('xgboost')),6)
    def test_runtime_disabled_and_permissions(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'AUTOHEAL_ADVANCED_INFERENCE':'0'}):
            c=create_app(Path(d)/'db',operator_password='operator-test-password',viewer_password='viewer-test-password').test_client()
            self.assertEqual(c.post('/api/advanced-inference/xgboost',json={'features':example('xgboost')},headers=creds('operator')).status_code,503)
            self.assertEqual(c.post('/api/advanced-inference/xgboost',json={'features':example('xgboost')},headers=creds('viewer')).status_code,403)
    @unittest.skipUnless(os.environ.get('AUTOHEAL_TEST_ADVANCED')=='1','Optional CPU models not installed')
    def test_actual_checkpoint_predictions(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'AUTOHEAL_ADVANCED_INFERENCE':'1'}):
            c=create_app(Path(d)/'db').test_client()
            for kind in ('xgboost','lstm','gnn','bert'):
                r=c.post('/api/advanced-inference/'+kind,json={'features':example(kind)})
                self.assertEqual(r.status_code,200,r.get_data(as_text=True))
                self.assertTrue(r.json['advisory_only'])
                if kind=='gnn':self.assertEqual(len(r.json['ranked_services']),5)
                else:self.assertGreaterEqual(r.json['score'],0)
            samples=[dict(zip(('cpu','memory','latency','errors'),row)) for row in example('xgboost')]
            self.assertIn('score',c.post('/api/forecast',json={'samples':samples}).json['xgboost'])
