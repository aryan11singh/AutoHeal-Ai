"""Ship structured application JSONL logs to the local AutoHeal API.

Usage: python collector.py application.jsonl --follow
No remote targets. The service stores aggregated triage summaries only.
"""
import argparse
import base64
import json
import os
import sys
import time
from uuid import uuid4
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from intelligence import log_triage

URL='http://127.0.0.1:5050/api/logs/ingest'

def parse_entries(lines):
    records=[]; bad=0
    for line in lines:
        if not line.strip(): continue
        try:
            record=json.loads(line)
            log_triage([record])
            records.append(record)
        except (ValueError, TypeError): bad+=1
    return records,bad

def send(records):
    if not records: return
    body=json.dumps({'entries':records},ensure_ascii=False).encode('utf-8')
    if len(body)>65000:
        if len(records)==1: raise ValueError('Log record exceeds request limit.')
        at=len(records)//2; send(records[:at]); send(records[at:]); return
    headers={'Content-Type':'application/json','Idempotency-Key':uuid4().hex}
    collector_password=os.environ.get('AUTOHEAL_COLLECTOR_PASSWORD')
    password=collector_password or os.environ.get('AUTOHEAL_PASSWORD')
    if password: headers['Authorization']='Basic '+base64.b64encode((('collector:' if collector_password else 'operator:')+password).encode()).decode()
    for attempt in range(3):
        try:
            with urlopen(Request(URL,data=body,headers=headers),timeout=10) as response:
                if response.status not in (200,201): raise ValueError('Collector response not accepted.')
                print(f'Accepted {len(records)} log records.',flush=True);return
        except HTTPError as e:
            if e.code<500 or attempt==2: raise
        except URLError:
            if attempt==2: raise
        time.sleep(2**attempt)

def collect(path,follow):
    with open(path,encoding='utf-8') as stream:
        batch=[]
        while True:
            pos=stream.tell(); line=stream.readline()
            if line and (line.endswith('\n') or not follow):
                batch.append(line)
                if len(batch)<20: continue
            elif line and follow: stream.seek(pos)
            if batch:
                records,bad=parse_entries(batch)
                if bad: print(f'Skipped {bad} invalid records.',file=sys.stderr)
                send(records); batch=[]
            if not line and not follow: return
            if follow and (not line or not line.endswith('\n')): time.sleep(1)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('file'); parser.add_argument('--follow',action='store_true'); args=parser.parse_args()
    try: collect(args.file,args.follow)
    except KeyboardInterrupt: pass
    except (OSError,URLError,ValueError) as exc:
        print(f'Collector stopped: {type(exc).__name__}. Check local service and file.',file=sys.stderr); sys.exit(1)
