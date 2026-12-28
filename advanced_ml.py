"""Advanced AutoHeal research benchmarks. Run with optional CPU ML dependencies.

Real HDFS event-sequence labels are used only for BERT; synthetic telemetry and
graphs are explicitly labeled as controlled lab benchmarks. Raw logs stay private
to the training runner. No model executes repair actions.
"""
import argparse
from collections import defaultdict, Counter
import csv
import hashlib
import json
from pathlib import Path
import re

import numpy as np
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support, accuracy_score
from sklearn.model_selection import train_test_split
from intelligence import trajectories

BLOCK = re.compile(r'blk_-?\d+')
SEED = 24
NODES = ('gateway','orders','payments','inventory','database')
EDGES = ((0,1),(0,2),(1,3),(1,4),(2,4),(3,4))


def binary_metrics(y, pred):
    p,r,f,_ = precision_recall_fscore_support(y,pred,average='binary',zero_division=0)
    return {'precision':round(float(p),4),'recall':round(float(r),4),'f1':round(float(f),4),
            'confusion_matrix':confusion_matrix(y,pred,labels=[0,1]).tolist()}


def hdfs_sessions(log_csv, label_csv):
    """Group event IDs by actual HDFS block label. Never use raw text as a feature."""
    labels = {}
    with open(label_csv,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            value = row['Label'].strip().lower()
            if value in ('normal','anomaly'):
                labels[row['BlockId'].strip()] = int(value=='anomaly')
    blocks = defaultdict(list)
    line_count=0
    with open(log_csv,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            line_count += 1
            event = row['EventId'].strip()
            if not event: continue
            for block in set(BLOCK.findall(row['Content'])):
                if block in labels: blocks[block].append(event)
    sequences=[blocks[b] for b in sorted(blocks)]
    y=np.array([labels[b] for b in sorted(blocks)],dtype=np.int64)
    if len(sequences)<20 or len(set(y)) != 2:
        raise ValueError('HDFS sample must contain enough labeled normal and anomalous block sessions.')
    return sequences,y,line_count


def encode_events(sequences, vocab, limit=48):
    result = np.zeros((len(sequences),limit),dtype=np.int64)
    for i,events in enumerate(sequences):
        tokens=[2]+[vocab.get(event,1) for event in events[:limit-1]]
        result[i,:len(tokens)]=tokens
    return result


def xgboost_benchmark(out):
    from xgboost import XGBClassifier
    x,y=trajectories(71,2400); xt,yt=trajectories(83,600)
    model=XGBClassifier(n_estimators=100,max_depth=4,learning_rate=.08,n_jobs=2,random_state=SEED,eval_metric='logloss')
    model.fit(x,y)
    pred=model.predict(xt)
    model.save_model(out/'xgboost_forecast.json')
    return {'model':'XGBoost','task':'next-sample threshold risk','source':'Independent synthetic trajectories',
        'train':len(x),'test':len(xt),**binary_metrics(yt,pred)}


def telemetry_windows(seed,n,fault=False):
    rng=np.random.default_rng(seed)
    x=rng.normal(0,0.4,(n,12,4)).astype(np.float32)
    x+=rng.normal(0,.35,(n,1,4)).astype(np.float32)
    if fault:
        for i in range(n):
            feature=i%4
            x[i,6:,feature]+=np.linspace(.5,4.0,6,dtype=np.float32)
    return x


def build_lstm():
    import torch
    from torch import nn
    class Autoencoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder=nn.LSTM(4,16,batch_first=True)
            self.decoder=nn.LSTM(16,16,batch_first=True)
            self.project=nn.Linear(16,4)
        def forward(self,x):
            _,(hidden,_)=self.encoder(x)
            memory=hidden[-1].unsqueeze(1).repeat(1,x.shape[1],1)
            decoded,_=self.decoder(memory)
            return self.project(decoded)
    return Autoencoder()


def lstm_benchmark(out):
    import torch
    from torch import nn
    torch.manual_seed(SEED)
    model=build_lstm()
    optim=torch.optim.Adam(model.parameters(),lr=.003)
    x=torch.from_numpy(telemetry_windows(100,1000))
    loader=torch.utils.data.DataLoader(x,batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(SEED))
    for _ in range(10):
        for batch in loader:
            optim.zero_grad(); loss=nn.functional.mse_loss(model(batch),batch);loss.backward();optim.step()
    model.eval()
    def scores(data):
        t=torch.from_numpy(data)
        with torch.no_grad(): return ((model(t)-t)**2).mean((1,2)).numpy()
    calibration=scores(telemetry_windows(101,200))
    threshold=float(np.quantile(calibration,.95))
    test=np.concatenate([telemetry_windows(102,200),telemetry_windows(103,200,True)])
    y=np.r_[np.zeros(200,dtype=int),np.ones(200,dtype=int)]
    pred=(scores(test)>threshold).astype(int)
    torch.save(model.state_dict(),out/'lstm_autoencoder.pt')
    return {'model':'LSTM sequence autoencoder','task':'reconstruction-based anomaly detection',
        'source':'Synthetic normalized telemetry; independent normal calibration and held-out fault windows',
        'train':1000,'calibration':200,'test':400,'threshold':threshold,**binary_metrics(y,pred)}


def graph_dataset(seed,n):
    rng=np.random.default_rng(seed)
    labels=rng.integers(0,len(NODES),size=n)
    x=rng.normal(0,.42,(n,len(NODES),3)).astype(np.float32)
    # A root affects itself and services that depend on it; all telemetry is synthetic.
    for i,root in enumerate(labels):
        x[i,root]+=np.array([1.8,1.3,1.6])
        for caller,dependency in EDGES:
            if dependency==root:
                x[i,caller]+=np.array([1.3,.3,1.0])
    return x,labels


def build_gnn():
    import torch
    from torch import nn
    adj=torch.eye(len(NODES))
    for a,b in EDGES: adj[a,b]=adj[b,a]=1
    adj=adj/adj.sum(1,keepdim=True)
    class GraphNetwork(nn.Module):
        def __init__(self):
            super().__init__()
            self.register_buffer('adj',adj)
            self.layer1=nn.Linear(6,16)
            self.layer2=nn.Linear(32,16)
            self.score=nn.Linear(16,1)
        def forward(self,x):
            h=torch.relu(self.layer1(torch.cat([x,self.adj@x],dim=-1)))
            h=torch.relu(self.layer2(torch.cat([h,self.adj@h],dim=-1)))
            return self.score(h).squeeze(-1)
    return GraphNetwork()


def gnn_benchmark(out):
    import torch
    from torch import nn
    torch.manual_seed(SEED)
    model=build_gnn()
    optim=torch.optim.Adam(model.parameters(),lr=.006)
    x,y=graph_dataset(201,1600);xt,yt=graph_dataset(202,400)
    loader=torch.utils.data.DataLoader(torch.utils.data.TensorDataset(torch.from_numpy(x),torch.from_numpy(y)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(SEED))
    for _ in range(15):
        for batch,labels in loader:
            optim.zero_grad();loss=nn.functional.cross_entropy(model(batch),labels);loss.backward();optim.step()
    model.eval()
    with torch.no_grad():pred=model(torch.from_numpy(xt)).argmax(1).numpy()
    torch.save(model.state_dict(),out/'service_graph_gnn.pt')
    return {'model':'Two-layer graph message-passing neural network','task':'root node localization',
        'source':'Synthetic service graph/fault propagation; fixed topology, not causal validation',
        'services':list(NODES),'edges':[list(e) for e in EDGES],'train':len(x),'test':len(xt),
        'accuracy':round(float(accuracy_score(yt,pred)),4),
        'largest-local-latency-baseline':round(float(accuracy_score(yt,xt[:,:,0].argmax(1))),4),
        'confusion_matrix':confusion_matrix(yt,pred,labels=list(range(len(NODES)))).tolist()}


def bert_benchmark(out,logs,labels):
    import torch
    from torch import nn
    from local_bert import BertConfig,BertForSequenceClassification
    torch.manual_seed(SEED)
    sequences,y,line_count=hdfs_sessions(logs,labels)
    tr,te=train_test_split(np.arange(len(y)),test_size=.25,stratify=y,random_state=SEED)
    # Training-only vocabulary; no block IDs, node addresses, messages or labels in features.
    vocab={event:i+3 for i,event in enumerate(sorted({event for idx in tr for event in sequences[idx]}))}
    xtr=encode_events([sequences[i] for i in tr],vocab);xte=encode_events([sequences[i] for i in te],vocab)
    config=BertConfig(vocab_size=len(vocab)+3,hidden_size=48,num_hidden_layers=2,num_attention_heads=4,
                      intermediate_size=96,max_position_embeddings=64,pad_token_id=0,num_labels=2)
    model=BertForSequenceClassification(config)
    optim=torch.optim.AdamW(model.parameters(),lr=.001)
    yn=y[tr];counts=np.bincount(yn,minlength=2)
    weights=torch.from_numpy((len(yn)/(2*counts)).astype(np.float32))
    loader=torch.utils.data.DataLoader(torch.utils.data.TensorDataset(torch.from_numpy(xtr),torch.from_numpy(yn)),batch_size=64,shuffle=True,generator=torch.Generator().manual_seed(SEED))
    model.train()
    for _ in range(6):
        for batch,lab in loader:
            optim.zero_grad()
            logits=model(input_ids=batch,attention_mask=(batch!=0)).logits
            loss=nn.functional.cross_entropy(logits,lab,weight=weights)
            loss.backward();optim.step()
    model.eval()
    predictions=[]
    with torch.no_grad():
        for batch in torch.from_numpy(xte).split(64):
            predictions.extend(model(input_ids=batch,attention_mask=(batch!=0)).logits.argmax(1).tolist())
    model.save_pretrained(out/'hdfs_event_bert',safe_serialization=True)
    (out/'hdfs_event_vocab.json').write_text(json.dumps(vocab,indent=2),encoding='utf-8')
    return {'model':'Small BERT sequence classifier trained from scratch','task':'HDFS labeled block-event anomaly classification; not text generation',
        'source':'Loglizer HDFS_100k structured sample and HDFS_v1 anomaly labels',
        'source_log_sha256':hashlib.sha256(Path(logs).read_bytes()).hexdigest(),
        'source_label_sha256':hashlib.sha256(Path(labels).read_bytes()).hexdigest(),
        'raw_lines':line_count,'labeled_sessions':len(y),'train':len(tr),'test':len(te),
        'train_anomalies':int(y[tr].sum()),'test_anomalies':int(y[te].sum()),
        'split':'Stratified disjoint block sessions (not chronological because sample block windows may be incomplete)',
        'vocabulary_size':len(vocab),'limitations':'Small from-scratch transformer on event IDs, not pretrained language BERT; historical HDFS sample, not target-company or future-outage performance.',
        **binary_metrics(y[te],predictions)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hdfs-logs',type=Path,required=True)
    parser.add_argument('--hdfs-labels',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=Path('advanced-artifacts'))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    import torch
    torch.set_num_threads(2)
    reports=[]
    for trainer in (xgboost_benchmark,lstm_benchmark,gnn_benchmark):
        report=trainer(args.output);reports.append(report);print(json.dumps(report),flush=True)
    report=bert_benchmark(args.output,args.hdfs_logs,args.hdfs_labels)
    reports.append(report);print(json.dumps(report),flush=True)
    (args.output/'advanced_model_report.json').write_text(json.dumps(reports,indent=2),encoding='utf-8')
    hashes={str(p.relative_to(args.output)):hashlib.sha256(p.read_bytes()).hexdigest() for p in args.output.rglob('*') if p.is_file()}
    (args.output/'sha256_manifest.json').write_text(json.dumps(hashes,indent=2),encoding='utf-8')

if __name__=='__main__':
    main()
