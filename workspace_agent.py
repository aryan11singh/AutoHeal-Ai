"""Outbound read-only AutoHeal AI agent. Requires Python and psutil; no command execution."""
import argparse
from collections import deque
import getpass
import json
import os
import time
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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cloud',required=True)
    parser.add_argument('--probe',required=True,help='Local HTTP health endpoint, e.g. http://127.0.0.1:8080/health')
    parser.add_argument('--interval',type=int,default=60)
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    try:
        endpoint=cloud_endpoint(args.cloud)
        probe=local_probe_url(args.probe)
        if args.interval<30:raise ValueError('Use an interval of at least 30 seconds.')
        key=os.environ.get('AUTOHEAL_SERVER_KEY') or getpass.getpass('Server API key: ')
        if not key.startswith('ah_') or len(key)!=46:raise ValueError('Invalid server key format.')
    except ValueError as exc:parser.error(str(exc))
    outcomes=deque(maxlen=20)
    while True:
        try:
            metrics=collect(probe,outcomes)
            result=send(endpoint,key,metrics)
            print('Telemetry accepted. Anomaly:',result.get('anomaly'),flush=True)
        except HTTPError as e:
            print('Telemetry rejected (HTTP '+str(e.code)+').',flush=True)
            if args.once:return 1
            if e.code in (401,403):return 1
        except (URLError,TimeoutError,OSError,RuntimeError,ValueError):
            print('Telemetry unavailable; check service and network.',flush=True)
            if args.once:return 1
        if args.once:return 0
        time.sleep(args.interval)


if __name__=='__main__':
    try:raise SystemExit(main())
    except KeyboardInterrupt:pass

