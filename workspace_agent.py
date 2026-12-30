"""Outbound AutoHeal agent. Monitoring-only by default; optional locally pinned Docker recovery."""
import argparse
from collections import deque
import getpass
import json
import os
import time
import re
import sqlite3
from contextlib import closing
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError, URLError
import psutil


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def cloud_endpoint(base):
    parts = urlsplit(base)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.path not in ('','/') or parts.query or parts.fragment:
        raise ValueError('Cloud URL must be an HTTPS origin, without credentials or a path.')
    return base.rstrip('/')+'/api/workspace/telemetry'


def local_probe_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ('http','https') or parts.hostname not in ('127.0.0.1','localhost','::1') or parts.username or parts.password or parts.fragment:
        raise ValueError('Probe must be an explicit loopback health endpoint on this server.')
    return url


def collect(probe, outcomes):
    started=time.monotonic()
    ok=False
    try:
        with OPENER.open(Request(probe,method='GET'),timeout=5) as r:
            ok=200<=r.status<300
    except (HTTPError,URLError,TimeoutError,OSError):
        pass
    latency=min(60000.,(time.monotonic()-started)*1000)
    outcomes.append(0 if ok else 1)
    return {'cpu':psutil.cpu_percent(interval=1),'memory':psutil.virtual_memory().percent,'latency':round(latency,2),'errors':round(100*sum(outcomes)/len(outcomes),2)}


def send(endpoint,key,metrics):
    req=Request(endpoint,data=json.dumps(metrics).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
    with OPENER.open(req,timeout=20) as response:
        if response.status != 201:raise RuntimeError('Unexpected intake response.')
        return json.loads(response.read(8192))


CONTAINER=re.compile(r'[0-9a-f]{64}')
JOB_ID=re.compile(r'[0-9a-f]{32}')
LEASE=re.compile(r'[A-Za-z0-9_-]{43}')

def healthy(probe):
    for attempt in range(4):
        try:
            with OPENER.open(Request(probe,method='GET'),timeout=3) as response:
                if 200<=response.status<300:return True
        except (HTTPError,URLError,TimeoutError,OSError):pass
        if attempt<3:time.sleep(2)
    return False

class RecoveryPolicy:
    """Agent-local, immutable container allowlist and persistent replay journal."""
    def __init__(self,container,rollback,journal):
        if not CONTAINER.fullmatch(container) or (rollback is not None and (not CONTAINER.fullmatch(rollback) or rollback==container)):
            raise ValueError('Use distinct full Docker container IDs.')
        self.container=container;self.rollback=rollback
        self.journal=Path(journal).absolute()
        if self.journal.is_symlink():raise ValueError('Journal cannot be a symlink.')
        fd=os.open(self.journal,os.O_CREAT|os.O_RDWR,0o600);os.close(fd)
        if os.name!='nt' and self.journal.stat().st_mode & 0o077:raise ValueError('Journal must be private (0600).')
        with closing(sqlite3.connect(self.journal)) as db, db:db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY)')
    def invoke(self,args):
        if os.name!='posix':return None
        env={k:v for k,v in os.environ.items() if not k.startswith('DOCKER_') and k!='AUTOHEAL_SERVER_KEY'}
        try:return subprocess.run(['docker','--host','unix:///var/run/docker.sock',*args],capture_output=True,text=True,timeout=20,check=False,env=env)
        except (OSError,subprocess.TimeoutExpired):return None
    def eligible(self,ident):
        result=self.invoke(['inspect','--type','container','--',ident])
        if result is None or result.returncode!=0:return False
        try:
            item=json.loads(result.stdout)[0]
            return item['Id']==ident and item['Config']['Labels'].get('com.autoheal.recovery')=='enabled' and not item['HostConfig']['Privileged']
        except (KeyError,TypeError,IndexError,ValueError,AttributeError):return False
    def running(self,ident):
        result=self.invoke(['inspect','--type','container','--',ident])
        if result is None or result.returncode!=0:return None
        try:
            item=json.loads(result.stdout)[0]
            return item['State']['Running'] if item['Id']==ident and type(item['State']['Running']) is bool else None
        except (KeyError,TypeError,IndexError,ValueError):return None
    def docker(self,action,ident):
        if action not in ('restart','start','stop') or ident not in (self.container,self.rollback) or not self.eligible(ident):return False
        result=self.invoke([action,'--',ident])
        return result is not None and result.returncode==0
    def execute(self,job,probe):
        local_probe_url(probe)
        if (not isinstance(job,dict) or set(job)!={'id','action','expires','lease'} or
            not isinstance(job['id'],str) or not JOB_ID.fullmatch(job['id']) or
            job['action']!='restart' or type(job['expires']) is not int or
            not time.time()<job['expires']<=time.time()+180 or
            not isinstance(job['lease'],str) or not LEASE.fullmatch(job['lease'])):return 'failed'
        with closing(sqlite3.connect(self.journal)) as db, db:inserted=db.execute('INSERT OR IGNORE INTO jobs VALUES(?)',(job['id'],)).rowcount
        if not inserted:return 'unknown'
        if not self.eligible(self.container) or (self.rollback and not self.eligible(self.rollback)):return 'failed'
        if self.running(self.container) is not True or (self.rollback and self.running(self.rollback) is not False):return 'failed'
        if time.time()>=job['expires']:return 'failed'
        if self.docker('restart',self.container) and healthy(probe):return 'succeeded'
        if not self.rollback:return 'failed'
        if self.running(self.rollback) is not False:return 'unknown'
        if not self.docker('stop',self.container):return 'unknown'
        if self.docker('start',self.rollback) and healthy(probe):return 'rolled_back'
        return 'unknown'

def recovery_request(endpoint,key,action,payload):
    url=endpoint.removesuffix('/telemetry')+'/recovery/'+action
    req=Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
    with OPENER.open(req,timeout=20) as response:
        if response.status!=200:raise RuntimeError('Unexpected recovery response.')
        return json.loads(response.read(8192))

def recover_once(endpoint,key,policy,probe):
    job=recovery_request(endpoint,key,'claim',{}).get('job')
    if job is None:return
    outcome=policy.execute(job,probe)
    if isinstance(job,dict) and isinstance(job.get('id'),str) and isinstance(job.get('lease'),str):
        recovery_request(endpoint,key,'result',{'id':job['id'],'lease':job['lease'],'outcome':outcome})
    print('Recovery result:',outcome,flush=True)



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cloud',required=True)
    parser.add_argument('--probe',required=True,help='Local HTTP health endpoint, e.g. http://127.0.0.1:8080/health')
    parser.add_argument('--interval',type=int,default=60)
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--recovery-container')
    parser.add_argument('--rollback-container')
    parser.add_argument('--recovery-journal',type=Path)
    args=parser.parse_args()
    try:
        endpoint=cloud_endpoint(args.cloud)
        probe=local_probe_url(args.probe)
        if args.interval<30:raise ValueError('Use an interval of at least 30 seconds.')
        key=os.environ.get('AUTOHEAL_SERVER_KEY') or getpass.getpass('Server API key: ')
        if not key.startswith('ah_') or len(key)!=46:raise ValueError('Invalid server key format.')
        if bool(args.recovery_container)!=bool(args.recovery_journal) or (args.rollback_container and not args.recovery_container):raise ValueError('Recovery requires a local container and journal.')
        policy=RecoveryPolicy(args.recovery_container,args.rollback_container,args.recovery_journal) if args.recovery_container else None
    except (ValueError,OSError,sqlite3.Error) as exc:parser.error(str(exc))
    outcomes=deque(maxlen=20)
    while True:
        try:
            metrics=collect(probe,outcomes)
            result=send(endpoint,key,metrics)
            print('Telemetry accepted. Anomaly:',result.get('anomaly'),flush=True)
            if policy:recover_once(endpoint,key,policy,probe)
        except HTTPError as e:
            print('Telemetry rejected (HTTP '+str(e.code)+').',flush=True)
            if args.once:return 1
            if e.code in (401,403):return 1
        except (URLError,TimeoutError,OSError,RuntimeError,ValueError,sqlite3.Error):
            print('Telemetry unavailable; check service and network.',flush=True)
            if args.once:return 1
        if args.once:return 0
        time.sleep(args.interval)


if __name__=='__main__':
    try:raise SystemExit(main())
    except KeyboardInterrupt:pass
