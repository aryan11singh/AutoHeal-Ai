"""End-to-end local ASGI integration with real optional model services.

Run after the project venv and the private Ollama model are installed. Uses a
temporary database and cannot alter an existing incident or host service.
"""
from pathlib import Path
import json
import os
import tempfile
from fastapi.testclient import TestClient
from advisor import local_advisor
from fastapi_app import create_fastapi_app
from advanced_runtime import example

def run():
    model=os.environ.get('AUTOHEAL_OLLAMA_MODEL','qwen2.5:0.5b-instruct')
    advisor=local_advisor(model,'http://127.0.0.1:11434/api/chat')
    os.environ['AUTOHEAL_ADVANCED_INFERENCE']='1'
    report={'model':model,'predictions':{}}
    with tempfile.TemporaryDirectory() as d:
        app=create_fastapi_app(Path(d)/'integration.db',advisor=advisor,operator_password='local-integration-test-password',viewer_password='local-viewer-test-password')
        with TestClient(app) as c:
            op=('operator','local-integration-test-password');viewer=('viewer','local-viewer-test-password')
            for kind in ('xgboost','lstm','gnn','bert','bert-temporal'):
                r=c.post('/api/advanced-inference/'+kind,auth=op,json={'features':example(kind)})
                assert r.status_code==200,(kind,r.text)
                result=r.json()
                assert result['advisory_only']
                report['predictions'][kind]=result
            incident=c.post('/api/simulate',auth=op,json={'scenario':'latency'}).json()['incident']
            r=c.post('/api/assistant',auth=op,json={'topic':'incident','incident_id':incident['id']})
            assert r.status_code==200 and r.json()['advice'].strip(),r.text
            assert c.get('/api/overview',auth=op).json()['incidents'][0]['status']=='open'
            report['incident_advice']='nonempty, no state change'
            assert c.post('/api/assistant',auth=viewer,json={'topic':'overview'}).status_code==403
            candidate=c.post('/api/code-repair/llm-start',auth=op,json={'scenario':'empty-average'})
            if candidate.status_code==200:
                assert candidate.json()['proposal_source']=='local-llm-validated'
                assert candidate.json()['candidate_tests']['passed']
                assert c.post('/api/code-repair/apply',auth=op).status_code==409
                assert c.post('/api/code-repair/approve',auth=op).status_code==200
                assert c.post('/api/code-repair/apply',auth=op).json()['state']=='recovered'
                report['llm_patch']='accepted exact AST; tested, operator approved, applied to isolated fixture'
            else:
                assert candidate.status_code in (422,502) and c.get('/api/code-repair',auth=op).json()['state']=='idle'
                report['llm_patch']='refused safely; no patch applied'
    print(json.dumps(report,indent=2))
    return report

if __name__=='__main__':run()
