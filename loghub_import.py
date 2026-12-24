"""Import a user-supplied structured LogHub CSV into aggregate log triage."""
import argparse
import csv
import json
import re
from pathlib import Path
from intelligence import log_triage
from collector import send

def convert_row(row):
    level=(row.get('Level') or '').strip().upper()
    level='DEBUG' if level=='TRACE' else level
    content=(row.get('Content') or '').strip()
    component=re.sub(r'[^A-Za-z0-9_.-]','_',str(row.get('Component') or 'unknown'))[:64]
    if level not in {'DEBUG','INFO','WARN','WARNING','ERROR','CRITICAL','FATAL'} or not content:return None
    # Do not retain other fields, identifiers, or anomaly ground-truth labels.
    return dict(service=component,level=level,message=content[:2000])

def import_csv(path,limit=2000,ingest=False):
    batch=[];accepted=0;rejected=0;error_count=0
    with Path(path).open(encoding='utf-8-sig',newline='',errors='replace') as stream:
        reader=csv.DictReader(stream)
        if not reader.fieldnames or not {'Level','Content'}.issubset(reader.fieldnames):raise ValueError('Expected structured CSV with Level, Content and optional Component.')
        for row in reader:
            if accepted+rejected>=limit:break
            converted=convert_row(row)
            if converted is None:rejected+=1;continue
            accepted+=1;batch.append(converted)
            if converted['level'] in {'ERROR','CRITICAL','FATAL'}:error_count+=1
            if len(batch)==20:
                if ingest:send(batch)
                else:log_triage(batch)
                batch=[]
        if batch:
            if ingest:send(batch)
            else:log_triage(batch)
    return dict(accepted=accepted,rejected=rejected,error_count=error_count,ingested=ingest,note='Log-level triage, not ground-truth anomaly evaluation.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('csv');parser.add_argument('--limit',type=int,default=2000);parser.add_argument('--ingest',action='store_true');args=parser.parse_args()
    if not 1<=args.limit<=1000000:parser.error('limit must be 1 to 1000000')
    print(json.dumps(import_csv(args.csv,args.limit,args.ingest),indent=2))
