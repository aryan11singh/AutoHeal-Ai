import unittest
from unittest.mock import patch
from trace_export import decode_otlp
from train_candidate import evaluate
from github_repair_draft import command,body

class EnterpriseToolsTests(unittest.TestCase):
    def test_otlp_strips_attributes_and_preserves_parent(self):
        p={'resourceSpans':[{'scopeSpans':[{'spans':[{'traceId':'a'*32,'spanId':'b'*16,'parentSpanId':'c'*16,'startTimeUnixNano':'1000000','endTimeUnixNano':'3000000','status':{'code':2},'attributes':[{'key':'secret','value':{'stringValue':'private'}}]}]}]}]}
        out=decode_otlp(p)
        self.assertEqual(out,[{'trace_id':'a'*32,'span_id':'b'*16,'parent_span_id':'c'*16,'duration_ms':2.0,'error':True}])
        self.assertNotIn('private',str(out))
    def test_candidate_chronological_holdout(self):
        # Deterministic labelled fixture; metrics are intentionally distinct.
        rows=[([30,45,120,0.4],0)]*80+[([30,45,120,0.4],0)]*10+[([98,98,3000,25],1)]*10
        model,report=evaluate(rows)
        self.assertEqual(report['train_count'],80)
        self.assertEqual(report['holdout_count'],20)
        self.assertIn('eligible_for_review',report)
        self.assertFalse(report['promoted'])
        with self.assertRaises(ValueError):evaluate(rows[:80])
    def test_draft_is_manual_and_excludes_private_evidence(self):
        argv=command('owner/repo','fix/incident','main')
        self.assertIn('--draft',argv)
        self.assertIn('--body-file',argv)
        text=body({'postmortem':{'verified_resolution':False},'investigation':{'secret':'do not export'}})
        self.assertNotIn('do not export',text)
        self.assertIn('not verified',text.lower())
        with self.assertRaises(ValueError):command('owner/repo','--help','main')
