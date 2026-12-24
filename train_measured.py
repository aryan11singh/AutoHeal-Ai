"""Collect actual probe latency from independent bounded child sessions and train."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from process_lab import ProcessLab
from measured_model import fit_model

def collect(sessions=12,per_class=6):
    rows=[]
    lab=ProcessLab()
    try:
        for session in range(1,sessions+1):
            started,code=lab.action('start');assert code==200
            for label in (0,1):
                if label:assert lab.action('degrade')[1]==200
                for sample in range(per_class):
                    state=lab.status(probe=True)
                    if not state['probe_ok'] or state['probe_latency_ms'] is None:raise RuntimeError('Probe did not complete; discard capture.')
                    rows.append(dict(session=session,sample=sample+1,label=label,latency_ms=state['probe_latency_ms'],rss_bytes=state['rss_bytes'],pid=state['pid'],source='observed_owned_child'))
            lab.action('stop')
    finally:lab.close()
    return rows

def train(dataset,model_path,sessions=12,per_class=6):
    rows=collect(sessions,per_class);dataset=Path(dataset);dataset.parent.mkdir(parents=True,exist_ok=True)
    with dataset.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    model=fit_model(rows);model['dataset_sha256']=hashlib.sha256(dataset.read_bytes()).hexdigest();model['dataset']=dataset.name
    model_path=Path(model_path);model_path.parent.mkdir(parents=True,exist_ok=True);model_path.write_text(json.dumps(model,indent=2),encoding='utf-8');return model

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--sessions',type=int,default=12);parser.add_argument('--per-class',type=int,default=6);args=parser.parse_args()
    if not 6<=args.sessions<=30 or not 3<=args.per_class<=20:parser.error('sessions 6-30, per-class 3-20')
    print(json.dumps(train('datasets/measured_latency.csv','models/measured_latency.json',args.sessions,args.per_class),indent=2))
