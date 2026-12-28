import os
from pathlib import Path
import tempfile
import unittest

@unittest.skipUnless(os.getenv('AUTOHEAL_TEST_ADVANCED')=='1','Optional CPU models')
class LocalBertTests(unittest.TestCase):
    def test_frozen_reference_logits(self):
        import torch
        from local_bert import BertForSequenceClassification
        x=torch.tensor([[2,3,4,5,0,0],[2,5,8,7,9,0],[2,1,0,0,0,0]])
        references=[('models/advanced/hdfs_event_bert',[[-1.856584072,1.811137199],[-1.856070399,1.810689807],[-1.857972383,1.812359571]]),('models/bert-temporal/candidate',[[-2.031543255,1.957612872],[-2.029788256,1.955626249],[-2.033485413,1.960317850]])]
        for root,expected in references:
            with self.subTest(root=root),torch.inference_mode():
                m=BertForSequenceClassification.from_pretrained(Path(root))
                result=m(input_ids=x,attention_mask=x!=0).logits
                torch.testing.assert_close(result,torch.tensor(expected),atol=2e-5,rtol=2e-5)
    def test_train_and_safetensors_round_trip(self):
        import torch
        from local_bert import BertConfig,BertForSequenceClassification
        m=BertForSequenceClassification(BertConfig(vocab_size=22));x=torch.tensor([[2,3,4,0],[2,5,6,7]])
        loss=torch.nn.functional.cross_entropy(m(x,x!=0).logits,torch.tensor([0,1]));loss.backward();torch.optim.AdamW(m.parameters()).step();m.eval()
        with tempfile.TemporaryDirectory() as d,torch.inference_mode():
            m.save_pretrained(d);reloaded=BertForSequenceClassification.from_pretrained(d)
            torch.testing.assert_close(m(x,x!=0).logits,reloaded(x,x!=0).logits)
