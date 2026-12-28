"""Temporal HDFS BERT research candidate. Train/validation/test split is by
block session, using the v13 outer held-out indices; no absolute timestamps,
block IDs, host addresses or raw text become model features or artifacts.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.metrics import fbeta_score
from advanced_ml import BLOCK, SEED, binary_metrics, hdfs_sessions

def temporal_sessions(log_csv,label_csv):
    # Same inclusion and stable block order as the earlier event-only benchmark.
    labels={}
    with open(label_csv,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            label=row['Label'].strip().lower()
            if label in ('normal','anomaly'):labels[row['BlockId'].strip()]=int(label=='anomaly')
    blocks=defaultdict(list);lines=0
    with open(log_csv,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            lines+=1
            event=row['EventId'].strip()
            if not event:continue
            try:stamp=datetime.strptime(row['Date'].zfill(6)+row['Time'].zfill(6),'%y%m%d%H%M%S')
            except ValueError:stamp=None
            for block in set(BLOCK.findall(row['Content'])):
                if block in labels:blocks[block].append((event,stamp))
    sequences=[blocks[b] for b in sorted(blocks)]
    y=np.array([labels[b] for b in sorted(blocks)],dtype=np.int64)
    return sequences,y,lines

def tokens(sequence):
    result=[];previous=None
    for event,stamp in sequence:
        if previous is None or stamp is None:gap='start'
        else:
            elapsed=(stamp-previous).total_seconds()
            gap='backward' if elapsed<0 else str(int(np.searchsorted([0,1,3,10,30,120,600,3600],elapsed,side='left')))
        result.extend(['event:'+event,'gap:'+gap])
        previous=stamp
    return result

def encode(sequences,vocab,limit=96):
    out=np.zeros((len(sequences),limit),dtype=np.int64)
    for i,sequence in enumerate(sequences):
        seq=[2]+[vocab.get(t,1) for t in tokens(sequence)[:limit-1]]
        out[i,:len(seq)]=seq
    return out

def train(logs,labels,out):
    import torch
    from torch import nn
    from local_bert import BertConfig,BertForSequenceClassification
    torch.set_num_threads(2);torch.manual_seed(SEED+2)
    sequences,y,lines=temporal_sessions(logs,labels)
    original_labels=hdfs_sessions(logs,labels)[1]
    assert np.array_equal(y,original_labels),'Outer experiment session alignment failed.'
    outer,holdout=train_test_split(np.arange(len(y)),test_size=.25,stratify=y,random_state=SEED)
    train_idx,val_idx=train_test_split(outer,test_size=.2,stratify=y[outer],random_state=SEED+1)
    assert not set(train_idx)&set(val_idx) and not set(outer)&set(holdout)
    vocab={t:i+3 for i,t in enumerate(sorted({t for idx in train_idx for t in tokens(sequences[idx])}))}
    def encoded(indices):return torch.from_numpy(encode([sequences[i] for i in indices],vocab))
    config=BertConfig(vocab_size=len(vocab)+3,hidden_size=48,num_hidden_layers=2,num_attention_heads=4,intermediate_size=96,max_position_embeddings=128,pad_token_id=0,num_labels=2)
    model=BertForSequenceClassification(config)
    optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
    yn=y[train_idx];counts=np.bincount(yn,minlength=2)
    weights=torch.from_numpy((len(yn)/(2*counts)).astype(np.float32))
    loader=torch.utils.data.DataLoader(torch.utils.data.TensorDataset(encoded(train_idx),torch.from_numpy(yn)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(SEED+2))
    def probabilities(indices):
        model.eval()
        with torch.inference_mode():
            return np.concatenate([torch.softmax(model(input_ids=b,attention_mask=b!=0).logits,dim=-1)[:,1].numpy() for b in encoded(indices).split(64)])
    best=None
    for epoch in range(1,13):
        model.train()
        for batch,lab in loader:
            optimizer.zero_grad()
            loss=nn.functional.cross_entropy(model(input_ids=batch,attention_mask=batch!=0).logits,lab,weight=weights)
            loss.backward();optimizer.step()
        val=probabilities(val_idx)
        for threshold in np.r_[np.linspace(.05,.95,37),.97,.98,.99]:
            pred=val>=threshold
            metrics=binary_metrics(y[val_idx],pred)
            if metrics['precision']<.60:continue
            score=fbeta_score(y[val_idx],pred,beta=2,zero_division=0)
            key=(score,metrics['precision'],threshold)
            if best is None or key>best[0]:
                best=(key,epoch,float(threshold),metrics,{k:v.detach().clone() for k,v in model.state_dict().items()})
        print('epoch',epoch,'best validation F2',None if best is None else round(best[0][0],4),flush=True)
    if best is None:raise RuntimeError('No temporal candidate met validation precision floor.')
    _,epoch,threshold,val_metrics,state=best
    model.load_state_dict(state)
    test_metrics=binary_metrics(y[holdout],probabilities(holdout)>=threshold)
    report={'model':'Temporal HDFS BERT candidate','source_rows':lines,'train':len(train_idx),'validation':len(val_idx),'test':len(holdout),'epoch':epoch,'threshold':threshold,'selection':'Validation F2 with precision >= .60; original outer test indices held out','features':'Event IDs alternating with bucketed relative inter-event gaps; no raw messages, absolute timestamps or identifiers','validation_metrics':val_metrics,'test_metrics':test_metrics,'baseline_v13':{'precision':.9737,'recall':.4744,'f1':.6379},'source_log_sha256':hashlib.sha256(Path(logs).read_bytes()).hexdigest(),'source_label_sha256':hashlib.sha256(Path(labels).read_bytes()).hexdigest(),'risk':'Research-only; temporal data and session truncation may not generalize.'}
    out.mkdir(parents=True,exist_ok=True)
    model.save_pretrained(out/'candidate',safe_serialization=True)
    (out/'vocab.json').write_text(json.dumps(vocab,indent=2),encoding='utf-8')
    (out/'temporal_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hdfs-logs',type=Path,required=True)
    p.add_argument('--hdfs-labels',type=Path,required=True)
    p.add_argument('--output',type=Path,default=Path('.local-runtime/bert-temporal'))
    a=p.parse_args();train(a.hdfs_logs,a.hdfs_labels,a.output)
