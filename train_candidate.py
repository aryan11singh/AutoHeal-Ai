"""Offline chronological model candidate evaluation; never promotes a model."""
import argparse
import csv
import json
import math
from pathlib import Path
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_score,recall_score,confusion_matrix

FEATURES=('cpu','memory','latency','errors')
def evaluate(rows):
    if not 100<=len(rows)<=100000:raise ValueError('Supply 100–100,000 time-ordered labelled samples.')
    for values,label in rows:
        if len(values)!=4 or any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=maximum for v,maximum in zip(values,(100,100,60000,100))) or type(label) is not int or label not in (0,1):
            raise ValueError('Invalid sample or label.')
    split=int(.8*len(rows));train,holdout=rows[:split],rows[split:]
    normal=[x for x,y in train if y==0]
    actual=[y for _,y in holdout]
    if len(normal)<30 or actual.count(1)<5 or actual.count(0)<5:raise ValueError('Need at least 30 normal training records and five of each class in the chronological holdout.')
    model=IsolationForest(n_estimators=100,contamination=.025,random_state=24,n_jobs=1).fit(normal)
    pred=[int(v==-1) for v in model.predict([x for x,_ in holdout])]
    tn,fp,fn,tp=confusion_matrix(actual,pred,labels=[0,1]).ravel()
    precision=float(precision_score(actual,pred,zero_division=0));recall=float(recall_score(actual,pred,zero_division=0));fpr=float(fp/(fp+tn))
    return model,dict(train_count=len(train),normal_train_count=len(normal),holdout_count=len(holdout),precision=precision,recall=recall,false_positive_rate=fpr,confusion_matrix=[[int(tn),int(fp)],[int(fn),int(tp)]],eligible_for_review=bool(precision>=.8 and recall>=.8 and fpr<=.1),gate=dict(precision_min=.8,recall_min=.8,fpr_max=.1),promoted=False,note='Candidate only; labels and chronological ordering are operator-supplied. No serving model change.')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('csv',type=Path);parser.add_argument('--report',type=Path,required=True);parser.add_argument('--artifact',type=Path)
    args=parser.parse_args()
    if args.csv.stat().st_size>32*1024*1024:parser.error('CSV exceeds 32 MiB.')
    with args.csv.open(newline='',encoding='utf-8') as src:
        reader=csv.DictReader(src)
        if set(reader.fieldnames or [])!=set(FEATURES+('label',)):parser.error('Required columns: cpu,memory,latency,errors,label in chronological row order.')
        rows=[]
        for r in reader:
            rows.append(([float(r[k]) for k in FEATURES],int(r['label'])))
            if len(rows)>100000:parser.error('Too many rows.')
    model,report=evaluate(rows)
    if args.artifact and report['eligible_for_review']:
        import joblib
        with args.artifact.open('xb') as dest:joblib.dump(model,dest)
    with args.report.open('x',encoding='utf-8') as dest:json.dump(report,dest,indent=2)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
