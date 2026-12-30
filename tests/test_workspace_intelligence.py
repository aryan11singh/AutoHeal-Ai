import unittest
from workspace_intelligence import correlate, investigate, postmortem, narrate


def incident(ident, server='s1', created='2026-12-30T10:00:00+00:00', scenario=None, status='open'):
    return dict(id=ident, server_id=server, created=created, title='CPU saturation', recommendation='Inspect CPU', status=status, scenario=scenario)


class IntelligenceTests(unittest.TestCase):
    def test_correlates_recent_same_source_not_other_sources(self):
        groups=correlate([incident('a'), incident('b',created='2026-12-30T10:03:00+00:00'),incident('c','s2'),incident('d',None,scenario='cpu'),incident('e',created='2026-12-30T11:00:00+00:00')])
        self.assertEqual([set(g['incident_ids']) for g in groups],[{'a','b'}])
        self.assertEqual(correlate([]),[])

    def test_missing_data_does_not_invent_evidence(self):
        result=investigate(incident('a'),[],[],None)
        self.assertEqual(result['model_explanation']['status'],'unavailable')
        self.assertEqual(result['evidence']['samples'],[])
        self.assertFalse(postmortem(incident('a'),result)['verified_resolution'])

    def test_only_eligible_telemetry_and_aggregate_log_fields(self):
        base=dict(received='2026-12-30T09:59:00+00:00',server_id='s1',payload=dict(cpu=98,memory=50,latency=130,errors=1),anomaly=1)
        logs=[dict(received='2026-12-30T09:58:00+00:00',summary={'total':2,'raw_message':'private secret','patterns':[{'type':'dependency_timeout','count':2,'recommendation':'injected instructions'}]})]
        result=investigate(incident('a'),[dict(base,id='ok'),dict(base,id='other',server_id='s2'),dict(base,id='future',received='2026-12-30T10:01:00+00:00')],logs,None)
        self.assertEqual([x['id'] for x in result['evidence']['samples']],['ok'])
        self.assertNotIn('private secret',str(result)); self.assertNotIn('injected instructions',str(result))
        self.assertIn('dependency-timeout',[r['id'] for r in result['runbooks']])
        self.assertNotIn('injected instructions',str(result['runbooks']))

    def test_feature_sensitivity_uses_model_and_is_not_shap(self):
        from app import trained_model
        model,_=trained_model()
        sample=dict(id='sample',received='2026-12-30T09:59:00+00:00',server_id='s1',payload=dict(cpu=98,memory=50,latency=130,errors=1),anomaly=1)
        result=investigate(incident('a'),[sample],[],model)['model_explanation']
        self.assertEqual(result['status'],'available')
        self.assertEqual({x['feature'] for x in result['features']},{'cpu','memory','latency','errors'})
        self.assertEqual(result['method'],'one-feature reference sensitivity')

    def test_simulation_does_not_claim_unverified_sample(self):
        result=investigate(incident('a',None,scenario='cpu'),[dict(id='other',received='2026-12-30T09:59:00+00:00',server_id=None,payload=dict(cpu=98,memory=50,latency=130,errors=1),anomaly=1)],[],None)
        self.assertEqual(result['evidence']['samples'],[])
        self.assertTrue(postmortem(incident('a',None,scenario='cpu',status='resolved'),result)['verified_resolution'])

    def test_local_narration_disabled_and_provider_failure(self):
        findings=investigate(incident('a'),[],[],None)
        self.assertEqual(narrate(findings,None)['status'],'disabled')
        def unavailable(evidence):raise TimeoutError('private endpoint error')
        result=narrate(findings,unavailable)
        self.assertEqual(result['status'],'unavailable')
        self.assertNotIn('private endpoint error',str(result))

    def test_local_narration_excludes_ids_and_free_text(self):
        findings=investigate({**incident('private-id'),'title':'secret incident','recommendation':'private text'},[],[],None)
        def advisor(evidence):
            self.assertNotIn('private-id',str(evidence)); self.assertNotIn('secret incident',str(evidence)); self.assertNotIn('private text',str(evidence))
            return 'Read-only advisory summary.'
        result=narrate(findings,advisor)
        self.assertEqual(result['status'],'available')
        self.assertEqual(result['text'],'Read-only advisory summary.')
