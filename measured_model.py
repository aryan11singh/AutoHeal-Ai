"""Measured lab latency model, with process-session holdout and inert JSON weights."""
from pathlib import Path
import json
import math
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support, confusion_matrix

MODEL_PATH=Path(__file__).resolve().parent/'models'/'measured_latency.json'

def select_windows(rows):
    groups=sorted({int(r['session']) for r in rows})
    if len(groups)<3:raise ValueError('At least three independent process sessions required.')
    cutoff=max(1,int(len(groups)*2/3));train=set(groups[:cutoff]);test=set(groups[cutoff:])
    return [r for r in rows if int(r['session']) in train],[r for r in rows if int(r['session']) in test]

def _vectors(rows):
    return np.array([[math.log1p(float(r['latency_ms']))] for r in rows]),np.array([int(r['label']) for r in rows])

def fit_model(rows):
    training,testing=select_windows(rows);x,y=_vectors(training);xt,yt=_vectors(testing)
    if set(y)!={0,1} or set(yt)!={0,1}:raise ValueError('Both fault and normal classes required in train and test.')
    clf=LogisticRegression(random_state=42,max_iter=200).fit(x,y);pred=clf.predict(xt)
    p,r,f,_=precision_recall_fscore_support(yt,pred,average='binary',zero_division=0)
    return dict(name='Measured Lab Latency Logistic Regression',features=['log1p(probe_latency_ms)'],coefficient=float(clf.coef_[0,0]),intercept=float(clf.intercept_[0]),train_sessions=sorted({int(r['session']) for r in training}),test_sessions=sorted({int(r['session']) for r in testing}),train_samples=len(training),test_samples=len(testing),precision=round(float(p),4),recall=round(float(r),4),f1=round(float(f),4),confusion_matrix=confusion_matrix(yt,pred,labels=[0,1]).tolist(),source='Measured owned-child latency; controlled artificial fault; session holdout; not production data')

def predict(model,latency_ms):
    if not isinstance(latency_ms,(float,int)) or not math.isfinite(latency_ms) or latency_ms<0:raise ValueError('Invalid observed latency.')
    z=max(-60,min(60,model['coefficient']*math.log1p(latency_ms)+model['intercept']))
    return round(1/(1+math.exp(-z)),4)

def load_model(path=MODEL_PATH):
    if not path.is_file():return None
    model=json.loads(path.read_text(encoding='utf-8'))
    if model.get('features')!=['log1p(probe_latency_ms)'] or not all(isinstance(model.get(k),(float,int)) and math.isfinite(model[k]) for k in ('coefficient','intercept')):raise ValueError('Invalid measured model artifact.')
    return model
