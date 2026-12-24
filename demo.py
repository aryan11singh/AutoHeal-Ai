"""One-command deterministic portfolio demonstration using a temporary database."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from app import create_app

def run_demo(client):
    ids=[]
    for scenario in ('cpu','memory','latency','errors'):
        response=client.post('/api/simulate',json={'scenario':scenario})
        if response.status_code!=200 or not response.get_json()['anomaly']: raise RuntimeError('Demo scenario was not detected.')
        ids.append(response.get_json()['incident']['id'])
    ident=ids[2]
    before=client.get(f'/api/lab/{ident}').status_code
    blocked=client.post(f'/api/incidents/{ident}/recover').status_code
    assert client.post(f'/api/incidents/{ident}/approve').status_code==200
    assert client.post(f'/api/incidents/{ident}/rollback-test').status_code==200
    rollback=client.get(f'/api/lab/{ident}').status_code
    assert client.post(f'/api/incidents/{ident}/recover').status_code==200
    after=client.get(f'/api/lab/{ident}').status_code
    stable=[dict(cpu=32,memory=48,latency=135,errors=.4)]*6
    rising=[dict(cpu=30+7*i,memory=48+3*i,latency=140+95*i,errors=.4+.6*i) for i in range(6)]
    calm=client.post('/api/forecast',json={'samples':stable}).get_json()['risk_score']
    risk=client.post('/api/forecast',json={'samples':rising}).get_json()['risk_score']
    logs=[{'service':'gateway','level':'INFO','message':'request complete','latency_ms':120},{'service':'payments','level':'ERROR','message':'database connection timeout','latency_ms':2100},{'service':'worker','level':'WARN','message':'memory limit warning','latency_ms':300}]
    batch=client.post('/api/logs/ingest',json={'entries':logs}).get_json()
    totals=client.get('/api/overview').get_json()['counts']
    return dict(scenario_count=len(ids),recovery_verified=before==503 and blocked==409 and rollback==503 and after==200,initial_probe_code=before,unapproved_recovery_code=blocked,rollback_probe_code=rollback,recovered_probe_code=after,remaining_open=totals.get('open',0),resolved=totals.get('resolved',0),stable_risk=calm,rising_risk=risk,ingested_logs=batch['summary']['total'],data_source='Synthetic sandbox demonstration; not production telemetry')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--serve',action='store_true',help='Open a seeded temporary dashboard at 127.0.0.1:5050'); args=parser.parse_args()
    with TemporaryDirectory() as d:
        app=create_app(Path(d)/'demo.db'); report=run_demo(app.test_client()); print(json.dumps(report,indent=2),flush=True)
        if args.serve: app.run(host='127.0.0.1',port=5050,debug=False)
