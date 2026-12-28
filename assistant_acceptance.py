"""Real local model integration smoke test. No model output is executed."""
import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from base64 import b64encode

BASE='http://127.0.0.1:5050'
def call(path,body=None,role='operator'):
    password=os.environ['AUTOHEAL_PASSWORD' if role=='operator' else 'AUTOHEAL_VIEWER_PASSWORD']
    headers={'Authorization':'Basic '+b64encode((role+':'+password).encode()).decode(),'Content-Type':'application/json'}
    req=Request(BASE+path,headers=headers,data=None if body is None else json.dumps(body).encode())
    with urlopen(req,timeout=90) as r:return json.load(r)

if __name__=='__main__':
    for _ in range(60):
        try:
            if call('/healthz?ready=1')['status']=='ready':break
        except Exception:pass
        time.sleep(2)
    else:raise RuntimeError('AutoHeal readiness timed out.')
    status=call('/api/assistant/status')
    assert status['configured'] and status['model']
    incident=call('/api/simulate',{'scenario':'latency'})['incident']['id']
    output=call('/api/assistant',{'topic':'incident','incident_id':incident})
    assert output['advice'].strip() and output['model']==status['model'] and output['requires_approval']
    assert call('/api/overview')['incidents'][0]['status']=='open'
    call('/api/code-repair/start',{'scenario':'empty-average'})
    advice=call('/api/assistant',{'topic':'repair'})
    assert advice['advice'].strip() and call('/api/code-repair')['state']=='proposed'
    try:call('/api/assistant',{'topic':'overview'},role='viewer')
    except HTTPError as e:assert e.code==403
    else:raise AssertionError('Viewer must not invoke assistant')
    call('/api/code-repair/reset',{})
    try:
        candidate=call('/api/code-repair/llm-start',{'scenario':'empty-average'})
        assert candidate['proposal_source']=='local-llm-validated' and candidate['state']=='proposed'
        assert candidate['candidate_tests']['passed']
        print('Actual LLM patch accepted by AST policy; approval still required.')
    except HTTPError as e:
        assert e.code in (422,502) and call('/api/code-repair')['state']=='idle'
        print('Actual LLM patch refused safely; no repair state changed.',e.code)
    print('Verified actual local model:',status['model'],'; incident and repair advice with unchanged state; viewer denied.')
