"""Bounded acceptance against the disposable loopback TLS Compose stack."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
import ssl
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from uuid import uuid4

BASE = 'https://127.0.0.1:8443'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def run():
    # Never disable verification: CI explicitly trusts only its disposable CA.
    ctx = ssl.create_default_context(cafile=os.environ['AUTOHEAL_TLS_CERT_FILE'])
    credentials = {role: (role, os.environ[key]) for role, key in (
        ('operator', 'AUTOHEAL_PASSWORD'), ('viewer', 'AUTOHEAL_VIEWER_PASSWORD'),
        ('collector', 'AUTOHEAL_COLLECTOR_PASSWORD'))}

    def call(path, role=None, data=None, extra=None):
        headers = dict(extra or {})
        if role:
            headers['Authorization'] = 'Basic ' + base64.b64encode(':'.join(credentials[role]).encode()).decode()
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = Request(BASE + path, headers=headers, data=json.dumps(data).encode() if data is not None else None)
        start = time.perf_counter()
        try:
            with build_opener(ProxyHandler({}), HTTPSHandler(context=ctx), NoRedirect()).open(req, timeout=15) as response:
                result = (response.status, response.headers, response.read())
        except HTTPError as error:
            result = (error.code, error.headers, error.read())
        return (*result, (time.perf_counter()-start)*1000)

    for attempt in range(60):
        try:
            if call('/healthz?ready=1')[0] == 200:
                break
        except (URLError, OSError):
            pass
        time.sleep(1)
    else:
        raise RuntimeError('TLS staging did not become ready')

    def check(path, code, role=None, data=None, extra=None):
        result = call(path, role, data, extra)
        assert result[0] == code, f'{path} expected {code}, got {result[0]}'
        return result

    check('/api/overview', 401)
    _, response_headers, _, _ = check('/api/overview', 200, 'viewer')
    assert response_headers.get('Strict-Transport-Security')
    assert "script-src 'self'" in response_headers.get('Content-Security-Policy', '')
    assert response_headers.get('X-Content-Type-Options') == 'nosniff'
    assert response_headers.get('Cache-Control') == 'no-store'
    check('/api/simulate', 403, 'viewer', {'scenario':'cpu'})
    check('/api/overview', 403, 'collector')
    check('/api/simulate', 403, 'operator', {'scenario':'cpu'}, {'Origin':'https://invalid.example','X-Forwarded-Host':'invalid.example'})
    check('/api/simulate', 200, 'operator', {'scenario':'cpu'}, {'Origin':BASE,'X-Forwarded-Proto':'http'})
    check('/api/analyze', 413, 'operator', {'oversized':'x'*70000})
    payload = {'entries':[{'service':'staging-check','level':'INFO','message':'synthetic TLS acceptance'}]}
    key = uuid4().hex
    first = check('/api/logs/ingest',201,'collector',payload,{'Idempotency-Key':key})
    second = check('/api/logs/ingest',200,'collector',payload,{'Idempotency-Key':key})
    assert json.loads(first[2])['id'] == json.loads(second[2])['id']

    # Modest mixed read-only load, strictly on the ephemeral loopback stack.
    paths = ['/healthz?ready=1','/api/overview','/api/model/health','/metrics']
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(lambda i: call(paths[i % len(paths)], 'viewer'), range(200)))
    duration = time.perf_counter()-start
    assert all(r[0] == 200 for r in results), 'One or more TLS load requests failed'
    latencies = sorted(r[3] for r in results)
    print(json.dumps({'tls_certificate_verified':True,'security_acceptance_passed':True,
        'http_2xx':len(results),'concurrency':8,'duration_seconds':round(duration,3),
        'requests_per_second':round(len(results)/duration,2),'p50_ms':round(statistics.median(latencies),2),
        'p95_ms':round(latencies[189],2),'max_ms':round(latencies[-1],2),
        'scope':'Disposable loopback TLS stack, not production capacity or penetration certification'},indent=2))


if __name__ == '__main__':
    run()
