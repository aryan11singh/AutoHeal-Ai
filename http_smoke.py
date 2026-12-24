"""Bounded real loopback HTTP smoke/load benchmark; not a production capacity test."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError
import numpy as np
from werkzeug.serving import make_server
from app import create_app

def benchmark(total=60,workers=4):
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with TemporaryDirectory() as directory:
        app=create_app(Path(directory)/'http.db');server=make_server('127.0.0.1',0,app,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{server.server_port}'
        def call(path,method='GET'):
            req=Request(base+path,method=method,data=b'{}' if method=='POST' else None,headers={'Content-Type':'application/json'})
            start=time.perf_counter()
            try:
                with build_opener(ProxyHandler({})).open(req,timeout=8) as r:status=r.status;body=r.read()
            except HTTPError as e:status=e.code;body=e.read()
            return status,round((time.perf_counter()-start)*1000,3),body
        try:
            started=call('/api/process-lab/start','POST');assert started[0]==200
            first=json.loads(started[2]);assert first['probe_ok']
            crashed=json.loads(call('/api/process-lab/crash','POST')[2]);assert crashed['exit_code']==42
            assert call('/api/process-lab/recover','POST')[0]==409
            assert call('/api/process-lab/approve','POST')[0]==200
            restarted=call('/api/process-lab/recover','POST');assert restarted[0]==200 and json.loads(restarted[2])['pid']!=first['pid']
            paths=['/healthz','/api/overview','/api/process-lab','/metrics']
            beginning=time.perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool: results=list(pool.map(call,[paths[i%len(paths)] for i in range(total)]))
            duration=time.perf_counter()-beginning;latencies=[x[1] for x in results]
            assert all(x[0]==200 for x in results)
            report={'requests':total,'concurrency':workers,'http_2xx':sum(200<=x[0]<300 for x in results),'failed_requests':sum(x[0]!=200 for x in results),'duration_seconds':round(duration,3),'requests_per_second':round(total/duration,2),'p50_ms':round(float(np.percentile(latencies,50)),2),'p95_ms':round(float(np.percentile(latencies,95)),2),'max_ms':round(max(latencies),2),'process_crash_recovery_verified_over_http':True,'scope':'Loopback Flask development server, mixed read-only requests; not enterprise capacity validation'}
            assert call('/api/process-lab/stop','POST')[0]==200
            return report
        finally:
            app.extensions['process_lab'].close();server.shutdown();server.server_close();thread.join(timeout=5)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--requests',type=int,default=60);parser.add_argument('--concurrency',type=int,default=4);parser.add_argument('--output',default='datasets/http_smoke_report.json');args=parser.parse_args()
    if not 4<=args.requests<=1000 or not 1<=args.concurrency<=16:parser.error('Requests 4-1000, concurrency 1-16')
    report=benchmark(args.requests,args.concurrency);path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
