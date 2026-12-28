"""Recall-oriented HDFS experiment with untouched v13 outer holdout.

Threshold selection uses only a disjoint validation partition. The baseline
checkpoint is not overwritten. Publish only measured results and candidates.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.metrics import fbeta_score
from advanced_ml import SEED, hdfs_sessions, encode_events, binary_metrics

def train(logs,labels,out):
    import torch
    from torch import nn
    from local_bert import BertConfig,BertForSequenceClassification
    torch.set_num_threads(2);torch.manual_seed(SEED)
    sequences,y,lines=hdfs_sessions(logs,labels)
    outer,holdout=train_test_split(np.arange(len(y)),test_size=.25,stratify=y,random_state=SEED)
    train_idx,val_idx=train_test_split(outer,test_size=.2,stratify=y[outer],random_state=SEED+1)
    assert not set(train_idx)&set(val_idx) and not set(outer)&set(holdout)
    vocab={e:i+3 for i,e in enumerate(sorted({e for idx in train_idx for e in sequences[idx]}))}
    def encoded(indices):return torch.from_numpy(encode_events([sequences[i] for i in indices],vocab))
    x=encoded(train_idx)
    config=BertConfig(vocab_size=len(vocab)+3,hidden_size=48,num_hidden_layers=2,num_attention_heads=4,intermediate_size=96,max_position_embeddings=64,pad_token_id=0,num_labels=2)
    model=BertForSequenceClassification(config)
    optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
    yn=y[train_idx];counts=np.bincount(yn,minlength=2)
    weights=torch.from_numpy((len(yn)/(2*counts)).astype(np.float32))
    loader=torch.utils.data.DataLoader(torch.utils.data.TensorDataset(x,torch.from_numpy(yn)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(SEED))
    def probabilities(indices):
        model.eval()
        with torch.inference_mode():
            return np.concatenate([torch.softmax(model(input_ids=b,attention_mask=b!=0).logits,dim=-1)[:,1].numpy() for b in encoded(indices).split(64)])
    best=None
    for epoch in range(1,11):
        model.train()
        for batch,lab in loader:
            optimizer.zero_grad()
            loss=nn.functional.cross_entropy(model(input_ids=batch,attention_mask=batch!=0).logits,lab,weight=weights)
            loss.backward();optimizer.step()
        val=probabilities(val_idx)
        for threshold in np.linspace(.05,.95,37):
            pred=val>=threshold
            metrics=binary_metrics(y[val_idx],pred)
            if metrics['precision']<.60:continue
            score=fbeta_score(y[val_idx],pred,beta=2,zero_division=0)
            key=(score,metrics['precision'],threshold)
            if best is None or key>best[0]:
                best=(key,epoch,float(threshold),metrics,{k:v.detach().clone() for k,v in model.state_dict().items()})
    if best is None:raise RuntimeError('No candidate met the validation precision floor.')
    _,epoch,threshold,val_metrics,state=best
    model.load_state_dict(state)
    test_metrics=binary_metrics(y[holdout],probabilities(holdout)>=threshold)
    report={'model':'HDFS recall-oriented BERT candidate','source_rows':lines,'train':len(train_idx),'validation':len(val_idx),'test':len(holdout),'epoch':epoch,'threshold':threshold,'selection':'Validation-only maximum F2 with precision >= 0.60; original v13 outer test split untouched during selection','validation_metrics':val_metrics,'test_metrics':test_metrics,'baseline_v13':{'precision':.9737,'recall':.4744,'f1':.6379},'source_log_sha256':hashlib.sha256(Path(logs).read_bytes()).hexdigest(),'source_label_sha256':hashlib.sha256(Path(labels).read_bytes()).hexdigest(),'risk':'Research-only; recall/precision trade-off and distribution shift remain; not approved for automatic remediation.'}
    out.mkdir(parents=True,exist_ok=True)
    model.save_pretrained(out/'candidate',safe_serialization=True)
    (out/'vocab.json').write_text(json.dumps(vocab,indent=2))
    (out/'recall_report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hdfs-logs',type=Path,required=True)
    p.add_argument('--hdfs-labels',type=Path,required=True)
    p.add_argument('--output',type=Path,default=Path('bert-recall-artifacts'))
    a=p.parse_args();train(a.hdfs_logs,a.hdfs_labels,a.output)
