"""Forecast and structured-log triage, without external AI services."""
from collections import Counter
from functools import lru_cache
import math
import re
import numpy as np
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import precision_recall_fscore_support, confusion_matrix

WINDOW = 6
KEYS = ('cpu','memory','latency','errors')
THRESHOLDS = np.array([85,85,900,5])
MAXIMUM = np.array([100,100,60000,100])


def trajectories(seed, n):
    rng = np.random.default_rng(seed)
    windows, labels = [], []
    for i in range(n):
        start = rng.normal([30,48,135,.4], [7,6,25,.2])
        slope = rng.normal([0,0,0,0],[1.7,1.2,16,.1])
        if i % 5:
            feature = (i%5)-1
            slope[feature] += rng.uniform(.15,1.4)*(THRESHOLDS[feature]-start[feature])/WINDOW
        seq = np.clip(start + np.arange(WINDOW+1)[:,None]*slope + rng.normal(0,[1.3,1.2,12,.12],(WINDOW+1,4)),0,MAXIMUM)
        windows.append(seq[:WINDOW].ravel()); labels.append(int(np.any(seq[WINDOW]>=THRESHOLDS)))
    return np.array(windows),np.array(labels)

@lru_cache(maxsize=1)
def forecast_model():
    x,y=trajectories(71,2400); xt,yt=trajectories(83,600)
    model=make_pipeline(StandardScaler(),MLPClassifier(hidden_layer_sizes=(32,16),max_iter=300,early_stopping=True,random_state=71))
    model.fit(x,y)
    pred=model.predict(xt)
    p,r,f,_=precision_recall_fscore_support(yt,pred,average='binary',zero_division=0)
    return model,dict(name='Two-hidden-layer MLP',window=WINDOW,horizon_samples=1,training_samples=len(x),test_samples=len(xt),precision=round(float(p),3),recall=round(float(r),3),f1=round(float(f),3),confusion_matrix=confusion_matrix(yt,pred).tolist(),data_source='Independent synthetic trajectories; not production validated')


def forecast(samples):
    model,report=forecast_model()
    vector=np.array([[s[k] for k in KEYS] for s in samples]).reshape(1,-1)
    score=float(model.predict_proba(vector)[0,1])
    return dict(risk_score=round(score,4),risk_level='high' if score>=.7 else 'elevated' if score>=.4 else 'low',horizon_samples=1,model=report,note='Uncalibrated model score; next sample, not a time guarantee.')

PATTERNS = (
    ('dependency_timeout', ('timeout','timed out','connection refused'), 'Inspect dependency latency, connection pools and upstream availability.'),
    ('memory_pressure', ('out of memory','memory limit','oom'), 'Check allocation growth and process memory limits.'),
    ('database_error', ('database','deadlock','sql error'), 'Investigate database health and query contention.'),
    ('rate_limit', ('rate limit','too many requests','429'), 'Review request volume, backoff and rate limits.'),
    ('permission_error', ('permission denied','unauthorized','forbidden'), 'Check intended service identity and access policies.'),
)
LEVELS={'DEBUG','INFO','WARN','WARNING','ERROR','CRITICAL','FATAL'}
SERVICE=re.compile(r'[A-Za-z0-9_.-]{1,64}\Z')


def log_triage(entries):
    if not isinstance(entries,list) or not 1 <= len(entries)<=200:
        raise ValueError('Provide 1 to 200 structured log entries.')
    groups={}; patterns=Counter(); levels=Counter()
    for row in entries:
        if not isinstance(row,dict): raise ValueError('Each log must be an object.')
        service,level,message=row.get('service'),row.get('level'),row.get('message')
        if not isinstance(service,str) or not SERVICE.fullmatch(service) or not isinstance(level,str) or level.upper() not in LEVELS or not isinstance(message,str) or not 1<=len(message)<=2000:
            raise ValueError('Each log needs a valid service, level and message (1-2000 characters).')
        level=level.upper(); level='WARN' if level=='WARNING' else level
        group=groups.setdefault(service,{'total':0,'errors':0,'latencies':[]}); group['total']+=1
        levels[level]+=1
        if level in {'ERROR','CRITICAL','FATAL'}: group['errors']+=1
        latency=row.get('latency_ms')
        if latency is not None:
            if isinstance(latency,bool) or not isinstance(latency,(int,float)) or not math.isfinite(latency) or not 0<=latency<=60000: raise ValueError('latency_ms must be 0 to 60000.')
            group['latencies'].append(latency)
        if level in {'WARN','ERROR','CRITICAL','FATAL'}:
            for key,terms,_ in PATTERNS:
                if any(t in message.lower() for t in terms):
                    patterns[key]+=1; break
    services=[dict(service=name,total=g['total'],errors=g['errors'],error_rate=round(100*g['errors']/g['total'],2),p95_latency_ms=round(float(np.percentile(g['latencies'],95)),2) if g['latencies'] else None) for name,g in groups.items()]
    services.sort(key=lambda s:(-s['errors'],-s['total'],s['service']))
    hints={k:v for k,_,v in PATTERNS}
    return dict(total=len(entries),levels=dict(levels),services=services,patterns=[dict(type=k,count=n,recommendation=hints[k]) for k,n in patterns.most_common()],note='Pattern-based triage only. Raw messages are not retained or returned.')
