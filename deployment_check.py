"""Explicit loopback deployment acceptance: no real production services are touched."""
import argparse
import base64
import json
import os
import time
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from uuid import uuid4

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def loopback(base):
    url=urlsplit(base)
    if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost','::1') or url.username or url.password or url.query or url.fragment or url.path not in ('','/'):raise ValueError('Deployment checks only accept local loopback HTTP base URLs.')
    return base.rstrip('/')

def request(base,path,method='GET',credentials=None,payload=None,extra=None):
    headers={'Accept':'application/json',**(extra or {})}
    if credentials:headers['Authorization']='Basic '+base64.b64encode((':'.join(credentials)).encode()).decode()
    body=None
    if method=='POST':body=json.dumps(payload if payload is not None else {}).encode();headers['Content-Type']='application/json'
    req=Request(loopback(base)+path,method=method,data=body,headers=headers)
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=8) as response:return response.status,response.read()
    except HTTPError as error:return error.code,error.read()

def expected(response,code):
    if response[0]!=code:raise RuntimeError(f'Expected HTTP {code}; received {response[0]}.')
    return response[1]

def wait_for(operation,seconds=60):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            if operation():return
        except (URLError,OSError,ValueError):pass
        time.sleep(1)
    raise RuntimeError('Local deployment did not become ready within timeout.')

def check_stack(base,operator_password,viewer_password,collector_password,expected_db='PostgreSQL',monitoring=False,grafana_password=None):
    base=loopback(base);op=('operator',operator_password);viewer=('viewer',viewer_password);collector=('collector',collector_password)
    wait_for(lambda:request(base,'/healthz')[0]==200)
    wait_for(lambda:request(base,'/healthz?ready=1')[0]==200)
    expected(request(base,'/api/overview'),401)
    info=json.loads(expected(request(base,'/api/overview',credentials=op),200))
    if info['database']!=expected_db:raise RuntimeError('Database backend does not match expected deployment.')
    expected(request(base,'/api/process-lab/start','POST',viewer),403)
    expected(request(base,'/api/overview',credentials=collector),403)
    status=json.loads(expected(request(base,'/api/process-lab',credentials=op),200))
    if status['state']!='stopped':raise RuntimeError('A process lab is already active; stop it before acceptance testing.')
    started=False
    try:
        initial=json.loads(expected(request(base,'/api/process-lab/start','POST',op),200));started=True
        if not initial['probe_ok']:raise RuntimeError('Worker health probe failed.')
        crash=json.loads(expected(request(base,'/api/process-lab/crash','POST',op),200))
        if crash['exit_code']!=42:raise RuntimeError('Controlled crash did not exit as expected.')
        expected(request(base,'/api/process-lab/recover','POST',op),409)
        expected(request(base,'/api/process-lab/approve','POST',op),200)
        healed=json.loads(expected(request(base,'/api/process-lab/recover','POST',op),200))
        if not healed['probe_ok'] or healed['pid']==initial['pid']:raise RuntimeError('Owned worker restart did not validate.')
        metrics=expected(request(base,'/metrics',credentials=viewer),200).decode()
        if 'autoheal_process_lab_up 1' not in metrics:raise RuntimeError('Healthy worker metric missing.')
        key=uuid4().hex;payload={'entries':[{'service':'deployment-check','level':'INFO','message':'controlled synthetic acceptance check'}]}
        first=json.loads(expected(request(base,'/api/logs/ingest','POST',collector,payload,{'Idempotency-Key':key}),201));second=json.loads(expected(request(base,'/api/logs/ingest','POST',collector,payload,{'Idempotency-Key':key}),200))
        if first['id']!=second['id']:raise RuntimeError('Idempotency check failed.')
        if monitoring:
            def scraped():
                query='/api/v1/query?'+urlencode({'query':'autoheal_process_lab_up'})
                code,data=request('http://127.0.0.1:9090',query)
                return code==200 and any(float(x['value'][1])==1 for x in json.loads(data).get('data',{}).get('result',[]))
            wait_for(scraped,90)
            wait_for(lambda:request('http://127.0.0.1:3000','/api/health')[0]==200,90)
            if grafana_password:
                expected(request('http://127.0.0.1:3000','/api/dashboards/uid/autoheal-live',credentials=('admin',grafana_password)),200)
        return dict(database=info['database'],authorization_verified=True,readiness_verified=True,recovery_verified=True,ingestion_verified=True,prometheus_grafana_verified=monitoring,scope='Explicit local deployment acceptance against owned demo worker')
    finally:
        if started:expected(request(base,'/api/process-lab/stop','POST',op),200)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--database',choices=['PostgreSQL','SQLite'],default='PostgreSQL');parser.add_argument('--monitoring',action='store_true');args=parser.parse_args()
    credentials=[os.environ.get(name) for name in ('AUTOHEAL_PASSWORD','AUTOHEAL_VIEWER_PASSWORD','AUTOHEAL_COLLECTOR_PASSWORD')]
    if not all(credentials):parser.error('Set operator, viewer and collector passwords privately in your environment.')
    print(json.dumps(check_stack('http://127.0.0.1:5050',*credentials,expected_db=args.database,monitoring=args.monitoring,grafana_password=os.environ.get('GRAFANA_ADMIN_PASSWORD')),indent=2))
