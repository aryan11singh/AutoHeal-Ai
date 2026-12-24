"""Capture observed telemetry from controlled real child process recovery cycles."""
import argparse
import csv
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from app import create_app

FIELDS=['cycle','time_utc','action','state','current_pid','last_pid','exit_code','rss_bytes','probe_latency_ms','probe_ok','action_duration_ms','source']

def capture(path,cycles=3):
    rows=[]
    with TemporaryDirectory() as directory:
        app=create_app(Path(directory)/'measure.db');client=app.test_client()
        try:
            for cycle in range(1,cycles+1):
                for action in ('start','crash','approve','recover','stop'):
                    start=time.perf_counter();response=client.post('/api/process-lab/'+action);duration=round((time.perf_counter()-start)*1000,3)
                    if response.status_code!=200:raise RuntimeError(f'Controlled action failed: {action}')
                    r=response.get_json();rows.append(dict(cycle=cycle,time_utc=datetime.now(timezone.utc).isoformat(),action=action,state=r['state'],current_pid=r['pid'],last_pid=r['previous_pid'],exit_code=r['exit_code'],rss_bytes=r['rss_bytes'],probe_latency_ms=r['probe_latency_ms'],probe_ok=r['probe_ok'],action_duration_ms=duration,source='measured_owned_child_process'))
        finally:app.extensions['process_lab'].close()
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
    return rows

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--cycles',type=int,default=3);parser.add_argument('--output',default='datasets/process_lab_observed.csv');args=parser.parse_args()
    if not 1<=args.cycles<=20:parser.error('cycles must be 1 to 20')
    print(f'Captured {len(capture(args.output,args.cycles))} measured process events in {args.output}')
