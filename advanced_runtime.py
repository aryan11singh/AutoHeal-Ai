"""Verified local checkpoints with explicit supported input contracts; no remediation."""
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import math
import re
import numpy as np
from advanced_ml import NODES, build_lstm, build_gnn, encode_events, telemetry_windows, graph_dataset
from intelligence import KEYS, MAXIMUM, WINDOW, trajectories

ROOT=Path(__file__).resolve().parent/'models'/'advanced'
KINDS=('xgboost','lstm','gnn','bert','bert-temporal')

def verify(root):
    expected=json.loads((root/'sha256_manifest.json').read_text(encoding='utf-8'))
    required={'advanced_model_report.json','xgboost_forecast.json','lstm_autoencoder.pt','service_graph_gnn.pt','hdfs_event_vocab.json','hdfs_event_bert/config.json','hdfs_event_bert/model.safetensors'}
    if set(expected)!=required: raise RuntimeError('Invalid advanced checkpoint manifest.')
    for filename,digest in expected.items():
        if hashlib.sha256((root/filename).read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Advanced checkpoint integrity mismatch.')
    return json.loads((root/'advanced_model_report.json').read_text(encoding='utf-8'))

def matrix(value,rows,columns,minimum,maximum):
    if not isinstance(value,list) or len(value)!=rows or any(not isinstance(r,list) or len(r)!=columns for r in value):
        raise ValueError(f'Expected a {rows} by {columns} numeric array.')
    if any(type(v) not in (int,float) or not math.isfinite(v) for r in value for v in r):
        raise ValueError('Only finite numerical features are accepted.')
    array=np.array(value,dtype=np.float32)
    if np.any(array<minimum) or np.any(array>maximum):raise ValueError('Features outside supported bounds.')
    return array

@lru_cache(maxsize=4)
def load(kind,root=ROOT):
    reports=verify(root)
    if kind=='xgboost':
        from xgboost import XGBClassifier
        model=XGBClassifier(n_jobs=1);model.load_model(root/'xgboost_forecast.json')
        return model,None
    import torch
    if kind in ('lstm','gnn'):
        model=build_lstm() if kind=='lstm' else build_gnn()
        filename='lstm_autoencoder.pt' if kind=='lstm' else 'service_graph_gnn.pt'
        model.load_state_dict(torch.load(root/filename,map_location='cpu',weights_only=True))
        model.eval()
        return model,reports[1]['threshold'] if kind=='lstm' else None
    if kind=='bert':
        from transformers import BertForSequenceClassification
        model=BertForSequenceClassification.from_pretrained(root/'hdfs_event_bert',local_files_only=True,use_safetensors=True)
        model.eval()
        return model,json.loads((root/'hdfs_event_vocab.json').read_text(encoding='utf-8'))
    raise ValueError('Unknown model.')

def predict(kind,payload,root=ROOT):
    if kind not in KINDS or not isinstance(payload,dict) or set(payload)!={'features'}:
        raise ValueError('Choose a supported model and provide features only.')
    value=payload['features']
    if kind=='bert-temporal':
        from temporal_runtime import predict as predict_temporal
        return predict_temporal(value)
    if kind=='xgboost':
        x=matrix(value,WINDOW,4,0,MAXIMUM)
        model,_=load(kind,root)
        score=float(model.predict_proba(x.reshape(1,-1))[0,1])
        return {'score':score,'flag':score>=.5,'scope':'Synthetic-trained next-sample threshold risk; uncalibrated.'}
    if kind=='lstm':x=matrix(value,12,4,-12,12)
    elif kind=='gnn':x=matrix(value,5,3,-12,12)
    else:
        if not isinstance(value,list) or not 1<=len(value)<=47 or any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',v) for v in value):
            raise ValueError('Provide 1 to 47 structured HDFS event IDs, not raw log lines.')
    model,extra=load(kind,root)
    import torch
    with torch.inference_mode():
        if kind=='lstm':
            t=torch.from_numpy(x[None]);score=float(((model(t)-t)**2).mean())
            return {'score':score,'threshold':extra,'flag':score>extra,'scope':'Synthetic-normalized 12-window reconstruction error; not calibrated for real telemetry.'}
        if kind=='gnn':
            scores=torch.softmax(model(torch.from_numpy(x[None])),dim=-1)[0]
            return {'ranked_services':sorted([{'service':n,'score':float(scores[i])} for i,n in enumerate(NODES)],key=lambda r:-r['score']),'scope':'Fixed synthetic graph, normalized latency/error/load features; not causal evidence.'}
        ids=torch.from_numpy(encode_events([value],extra))
        score=float(torch.softmax(model(input_ids=ids,attention_mask=ids!=0).logits,dim=-1)[0,1])
        return {'score':score,'flag':score>=.5,'unknown_events':sum(v not in extra for v in value),'scope':'Historical HDFS block-event classifier; limited recall; not a sole detector.'}

def example(kind):
    if kind=='bert-temporal':
        from temporal_runtime import example as temporal_example
        return temporal_example()
    if kind=='xgboost': return trajectories(13,2)[0][1].reshape(6,4).tolist()
    if kind=='lstm': return telemetry_windows(13,1,True)[0].tolist()
    if kind=='gnn': return graph_dataset(13,1)[0][0].tolist()
    if kind=='bert': return list(json.loads((ROOT/'hdfs_event_vocab.json').read_text(encoding='utf-8')))[:8]
    raise ValueError('Unknown model.')
