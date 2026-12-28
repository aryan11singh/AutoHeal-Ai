"""Advisory temporal HDFS checkpoint; accepts only structured events and relative gaps."""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import numpy as np

ROOT=Path(__file__).resolve().parent/'models'/'bert-temporal'
FILES={'temporal_report.json','vocab.json','candidate/config.json','candidate/model.safetensors'}
GAPS={'start','backward',*(str(i) for i in range(9))}

def verify(root=ROOT):
    manifest=json.loads((root/'sha256_manifest.json').read_text(encoding='utf-8'))
    if set(manifest)!=FILES or any(hashlib.sha256((root/name).read_bytes()).hexdigest()!=manifest[name] for name in FILES):
        raise RuntimeError('Temporal checkpoint integrity mismatch.')
    report=json.loads((root/'temporal_report.json').read_text(encoding='utf-8'))
    vocab=json.loads((root/'vocab.json').read_text(encoding='utf-8'))
    return report,vocab

def encoded_features(value,vocab):
    if not isinstance(value,list) or not 1<=len(value)<=47:
        raise ValueError('Provide 1 to 47 structured event/gap pairs.')
    tokens=[]
    for i,row in enumerate(value):
        if (not isinstance(row,dict) or set(row)!={'event','gap'} or not isinstance(row['event'],str)
            or not re.fullmatch(r'E[0-9]{1,8}',row['event']) or not isinstance(row['gap'],str)
            or row['gap'] not in GAPS or (i==0 and row['gap']!='start')):
            raise ValueError('Use HDFS event IDs and gap buckets start, backward or 0–8; first gap must be start.')
        tokens.extend(('event:'+row['event'],'gap:'+row['gap']))
    out=np.zeros((1,96),dtype=np.int64)
    seq=[2]+[vocab.get(t,1) for t in tokens]
    out[0,:len(seq)]=seq
    return out,sum(t not in vocab for t in tokens)

@lru_cache(maxsize=1)
def load():
    report,vocab=verify()
    from local_bert import BertForSequenceClassification
    model=BertForSequenceClassification.from_pretrained(ROOT/'candidate',local_files_only=True,use_safetensors=True)
    model.eval()
    return model,report,vocab

def predict(value):
    # Validate the input before importing or initializing the optional ML runtime.
    _,vocab=verify()
    ids,unknown=encoded_features(value,vocab)
    model,report,_=load()
    import torch
    t=torch.from_numpy(ids)
    with torch.inference_mode():score=float(torch.softmax(model(input_ids=t,attention_mask=t!=0).logits,dim=-1)[0,1])
    threshold=report['threshold']
    return {'score':score,'threshold':threshold,'flag':score>=threshold,'unknown_tokens':unknown,'scope':'Research candidate: historical HDFS, validation-selected threshold; higher recall but lower precision than event-only baseline.'}

def example():
    return [{'event':'E5','gap':'start'},{'event':'E10','gap':'1'},{'event':'E11','gap':'2'}]
