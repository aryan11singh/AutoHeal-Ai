"""AutoHeal AI: local AIOps workbench; no host-changing recovery commands."""
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import json
import hmac
import hashlib
import re
import os
import math
import subprocess

import numpy as np
import psutil
from flask import Flask, jsonify, request, send_from_directory, g, redirect
from storage import Store
from advisor import local_advisor
from process_lab import ProcessLab
from code_repair_lab import CodeRepairLab, FIXTURES
from measured_model import load_model as load_measured_model, predict as predict_measured
from intelligence import WINDOW, forecast, forecast_model, log_triage
from sandbox_service import initial_state, probe, repair_plan, execute_plan
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_recall_fscore_support, confusion_matrix

FEATURES = ('cpu', 'memory', 'latency', 'errors')
SCENARIOS = {
    'cpu': ([98, 57, 830, 3.5], 'CPU saturation', 'Reduce simulated worker load; check for a runaway process.'),
    'memory': ([43, 99, 770, 4.2], 'Memory pressure', 'Recycle the simulated worker; investigate memory growth.'),
    'latency': ([60, 55, 3100, 14], 'Request latency spike', 'Reset the simulated dependency and verify response latency.'),
    'errors': ([38, 49, 510, 28], 'Error-rate surge', 'Restore the simulated healthy service state and inspect logs.'),
}
BASE = Path(__file__).resolve().parent

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def baseline(rng, n):
    return np.clip(rng.normal([32, 48, 135, .4], [8, 7, 30, .18], (n, 4)), [0, 0, 1, 0], [100, 100, 10000, 100])

@lru_cache(maxsize=1)
def trained_model():
    rng = np.random.default_rng(24)
    training = baseline(rng, 1800)
    model = IsolationForest(n_estimators=100, contamination=.025, random_state=24, n_jobs=1).fit(training)
    holdout = baseline(rng, 400)
    abnormal = np.concatenate([np.clip(rng.normal(v, [2,2,30,.4], (50,4)), [0,0,1,0], [100,100,10000,100]) for v,_,_ in SCENARIOS.values()])
    y = np.r_[np.zeros(len(holdout)), np.ones(len(abnormal))]
    pred = (model.predict(np.vstack([holdout, abnormal])) == -1).astype(int)
    p,r,f,_ = precision_recall_fscore_support(y,pred,average='binary',zero_division=0)
    report = dict(name='Isolation Forest', training_samples=len(training), test_samples=len(y), precision=round(float(p),3), recall=round(float(r),3), f1=round(float(f),3), confusion_matrix=confusion_matrix(y,pred).tolist(), data_source='Synthetic training and held-out test data (seed 24)', features=list(FEATURES))
    return model, report

def validate_metrics(data):
    if not isinstance(data, dict): raise ValueError('Provide a JSON object.')
    limits = [100, 100, 60000, 100]
    result = {}
    for key, maximum in zip(FEATURES, limits):
        v = data.get(key)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0 <= v <= maximum:
            raise ValueError(f'{key} must be a finite number between 0 and {maximum}.')
        result[key] = float(v)
    return result

def diagnosis(sample):
    # Heuristic attribution, not a proven causal diagnosis.
    ratios = {'cpu':sample['cpu']/75, 'memory':sample['memory']/80, 'latency':sample['latency']/400, 'errors':sample['errors']/3}
    key = max(ratios, key=ratios.get)
    return SCENARIOS[key][1:]

def create_app(db_path=BASE/'autoheal.db', operator_password=None, database_url=None, advisor=None, viewer_password=None, collector_password=None, oidc_config=None):
    app = Flask(__name__, static_folder=str(BASE/'static'))
    app.config['MAX_CONTENT_LENGTH'] = 65_536
    passwords={name:password for name,password in [('operator',operator_password),('viewer',viewer_password),('collector',collector_password)] if password is not None}
    if any(not isinstance(p,str) or len(p)<12 for p in passwords.values()): raise ValueError('Passwords must contain at least 12 characters.')
    if passwords and 'operator' not in passwords: raise ValueError('Configure operator password first.')
    if len(set(passwords.values()))!=len(passwords): raise ValueError('Role passwords must be distinct.')
    if oidc_config:
        from oidc import configure_oidc, session_role
        configure_oidc(app, oidc_config)
    @app.before_request
    def protect_local_api():
        g.role='operator' if not passwords and not oidc_config else 'anonymous'
        if request.path == '/healthz' or (oidc_config and request.path in ('/auth/login','/auth/callback','/auth/logout','/auth/signed-out')):
            return None
        if passwords or oidc_config:
            credentials=request.authorization
            username=credentials.username if credentials and credentials.type=='basic' else None
            expected=passwords.get(username)
            basic_valid=bool(expected and hmac.compare_digest((credentials.password or '').encode(),expected.encode()))
            if oidc_config:
                # Human roles must authenticate via Keycloak; only scoped collector Basic remains.
                g.role=session_role() or ('collector' if basic_valid and username=='collector' else 'anonymous')
                if g.role=='anonymous':
                    return redirect('/auth/login') if request.path=='/' else (jsonify(error='Keycloak sign-in required.'),401)
                if request.method=='POST' and g.role in ('operator','viewer') and request.headers.get('Origin') != request.host_url.rstrip('/'):
                    return jsonify(error='Same-origin session write required.'),403
            else:
                if not basic_valid:
                    return jsonify(error='Valid AutoHeal credentials required.'),401,{'WWW-Authenticate':'Basic realm="AutoHeal", charset="UTF-8"'}
                g.role=username
            if g.role=='viewer' and request.method not in ('GET','HEAD','OPTIONS'): return jsonify(error='Viewer is read-only.'),403
            if g.role=='collector' and (request.method!='POST' or request.path!='/api/logs/ingest'): return jsonify(error='Collector access limited to log ingestion.'),403
        origin = request.headers.get('Origin')
        if request.method == 'POST' and (request.headers.get('Sec-Fetch-Site') == 'cross-site' or (origin and origin != request.host_url.rstrip('/'))):
            return jsonify(error='Cross-origin write blocked.'), 403
    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        if request.path.startswith('/api/') or operator_password or oidc_config: response.headers['Cache-Control']='no-store'
        return response
    @app.errorhandler(413)
    def too_large(_): return jsonify(error='Request exceeds 64 KiB.'), 413
    register_operations(app, request, g, jsonify, send_from_directory, db_path, operator_password, database_url, advisor, passwords, oidc_config)
    return app


def register_operations(app, request, g, jsonify, send_from_directory, db_path, operator_password, database_url, advisor, passwords, oidc_config, local_web_auth=False):
    """Register one set of domain operations on Flask or the native ASGI router."""
    model, report = trained_model()
    store=Store(db_path,database_url)
    store.initialize()
    database=store.connect
    process_lab=ProcessLab()
    code_repair=CodeRepairLab()
    measured_model=load_measured_model()
    app.extensions['process_lab']=process_lab
    def measured_status(status):
        latency=status.get('probe_latency_ms')
        score=predict_measured(measured_model,latency) if measured_model is not None and status['probe_ok'] and latency is not None else None
        return {**status,'measured_latency_score':score,'measured_latency_model_available':measured_model is not None}
    def audit(db, ident, action, detail):
        db.execute('INSERT INTO audit(time,incident_id,action,detail) VALUES(?,?,?,?)',(now(),ident,action,detail))
    def incident_dict(row):
        data = dict(row); data['sample'] = json.loads(data['sample']); data['recovery'] = json.loads(data['recovery']) if data['recovery'] else None
        return data
    def analyze(sample, mode, scenario=None):
        vector = [[sample[k] for k in FEATURES]]
        anomaly = bool(model.predict(vector)[0] == -1)
        score = round(float(model.decision_function(vector)[0]),4)
        incident = None
        with database() as db:
            db.execute('INSERT INTO samples(time,mode,payload,anomaly) VALUES(?,?,?,?)',(now(),mode,json.dumps(sample),int(anomaly)))
            if anomaly:
                title, recommendation = diagnosis(sample)
                ident = db.insert('INSERT INTO incidents(created,status,title,recommendation,mode,sample,score) VALUES(?,?,?,?,?,?,?)',(now(),'open',title,recommendation,mode,json.dumps(sample),score))
                if scenario is not None: db.execute('INSERT INTO lab_states VALUES(?,?,?)',(ident,scenario,json.dumps(initial_state(scenario))))
                audit(db,ident,'detected','Isolation Forest flagged the sample; diagnosis is heuristic.')
                incident = incident_dict(db.execute('SELECT * FROM incidents WHERE id=?',(ident,)).fetchone())
        return {'anomaly':anomaly,'score':score,'incident':incident,'sample':sample,'mode':mode}
    @app.get('/healthz')
    def healthz():
        # Public probe intentionally exposes only a coarse status.
        if request.args.get('ready') != '1':
            return jsonify(status='ok')
        try:
            with store.connect() as db:
                db.execute('SELECT 1').fetchone()
        except Exception:
            app.logger.warning('Database readiness probe failed.')
            return jsonify(status='not_ready'),503
        return jsonify(status='ready')
    @app.get('/')
    def index(): return send_from_directory(app.static_folder,'index.html')
    @app.get('/react/')
    def react_index():
        if not (BASE/'static'/'react'/'index.html').is_file():return jsonify(error='React build is not installed; run npm run build under frontend.'),503
        return send_from_directory(str(BASE/'static'/'react'),'index.html')
    @app.get('/api/overview')
    def overview():
        with database() as db:
            incidents = [incident_dict(r) for r in db.execute('SELECT * FROM incidents ORDER BY id DESC LIMIT 100')]
            events = [dict(r) for r in db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 30')]
            samples = [{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('SELECT * FROM samples ORDER BY id DESC LIMIT 40')][::-1]
            counts = {r['status']:r['n'] for r in db.execute('SELECT status,count(*) n FROM incidents GROUP BY status')}
        return jsonify(model=report, incidents=incidents, audit=events, samples=samples, counts=counts, live_host={'cpu':psutil.cpu_percent(interval=.1),'memory':psutil.virtual_memory().percent,'disk':psutil.disk_usage(str(BASE.anchor)).percent}, safe_mode=True, authenticated_mode=operator_password is not None, database='PostgreSQL' if database_url else 'SQLite', advisor_enabled=advisor is not None, role=g.role, auth_mode='sso' if oidc_config else 'web' if local_web_auth else 'basic' if passwords else 'demo')
    @app.get('/api/model/health')
    def model_health():
        with database() as db:
            rows=list(db.execute("SELECT payload,anomaly FROM samples WHERE mode='observation' ORDER BY id DESC LIMIT 100"))
        n=len(rows)
        if n<20: return jsonify(observations=n,status='insufficient_data',shifted_features=[],note='At least 20 observation samples required; synthetic scenarios excluded.')
        values=np.array([[json.loads(r['payload'])[k] for k in FEATURES] for r in rows])
        shift=np.abs((np.median(values,axis=0)-np.array([32,48,135,.4]))/np.array([8,7,30,.18]))
        shifted=[key for key,z in zip(FEATURES,shift) if z>=3]
        rate=sum(r['anomaly'] for r in rows)/n
        return jsonify(observations=n,status='investigate' if shifted or rate>.1 else 'stable',shifted_features=shifted,anomaly_rate=round(rate,4),median_shift={k:round(float(v),2) for k,v in zip(FEATURES,shift)},note='Heuristic baseline shift; not ground-truth accuracy or proven model drift.')
    @app.get('/api/advanced-inference/status')
    def advanced_inference_status():
        from advanced_runtime import KINDS
        return jsonify(enabled=os.environ.get('AUTOHEAL_ADVANCED_INFERENCE')=='1',models=list(KINDS))
    @app.get('/api/advanced-inference/<kind>/example')
    def advanced_inference_example(kind):
        from advanced_runtime import example
        try: return jsonify(features=example(kind))
        except ValueError: return jsonify(error='Unknown model.'),404
    @app.post('/api/advanced-inference/<kind>')
    def advanced_inference(kind):
        if os.environ.get('AUTOHEAL_ADVANCED_INFERENCE')!='1': return jsonify(error='Advanced runtime is disabled.'),503
        from advanced_runtime import predict
        try: return jsonify(model=kind,**predict(kind,request.get_json(silent=True)),advisory_only=True)
        except ValueError as e: return jsonify(error=str(e)),400
        except Exception:
            app.logger.warning('Advanced checkpoint inference failed.')
            return jsonify(error='Advanced inference unavailable.'),503
    @app.get('/api/advanced-models')
    def advanced_models():
        report_path=BASE/'models'/'advanced'/'advanced_model_report.json'
        if not report_path.is_file():
            return jsonify(error='Offline training report is not installed.'),503
        from temporal_runtime import verify as verify_temporal
        try: temporal,_=verify_temporal()
        except (OSError,ValueError,RuntimeError): temporal=None
        return jsonify(scope='Offline benchmark only; not live inference or authorization',models=json.loads(report_path.read_text(encoding='utf-8')),temporal_candidate=temporal)
    @app.get('/api/code-repair')
    def code_repair_status():
        return jsonify(code_repair.status())
    @app.post('/api/code-repair/<action>')
    def code_repair_action(action):
        try:
            if action=='llm-start':
                payload=request.get_json(silent=True)
                scenario=payload.get('scenario') if isinstance(payload,dict) and set(payload)=={'scenario'} else None
                if not isinstance(scenario,str) or scenario not in FIXTURES:return jsonify(error='Select a known repair fixture.'),400
                if advisor is None or not callable(getattr(advisor,'propose',None)):return jsonify(error='Local LLM patch proposal is not configured.'),503
                if code_repair.status()['state'] not in ('idle','recovered'):return jsonify(error='Finish or reset the current repair first.'),409
                fixture=FIXTURES[scenario]
                try:source=advisor.propose({'source':fixture['source'],'issue':fixture['title'],'expected_result':fixture['checks'][0][2]})
                except Exception:return jsonify(error='Local LLM proposal unavailable or malformed.'),502
                if not isinstance(source,str):return jsonify(error='Local LLM proposal malformed.'),502
                try:return jsonify(code_repair.start(scenario,proposed_source=source))
                except ValueError:return jsonify(error='AI candidate rejected by fixture AST policy or regression checks. No patch applied.'),422
            if action=='start':
                payload=request.get_json(silent=True)
                if not isinstance(payload,dict) or not isinstance(payload.get('scenario'),str):
                    return jsonify(error='Select a known repair fixture.'),400
                return jsonify(code_repair.start(payload['scenario']))
            return jsonify(code_repair.action(action))
        except ValueError as error:
            return jsonify(error=str(error)),409
        except (OSError,RuntimeError,subprocess.SubprocessError):
            app.logger.warning('Isolated code repair validation failed.')
            return jsonify(error='Repair validation unavailable; original source retained.'),503
    @app.get('/api/process-lab')
    def process_status(): return jsonify(measured_status(process_lab.status(probe=True)))
    @app.get('/api/process-lab/model')
    def process_model():
        if measured_model is None:return jsonify(error='Measured model not generated; run train_measured.py.'),503
        return jsonify(measured_model)
    @app.post('/api/process-lab/<action>')
    def process_action(action):
        result,status=process_lab.action(action)
        if status==200:
            with database() as db: db.execute('INSERT INTO process_events(time,action,payload) VALUES(?,?,?)',(now(),action,json.dumps(result)))
        return jsonify(result),status
    @app.get('/api/process-lab/events')
    def process_events():
        with database() as db: return jsonify(events=[{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('SELECT * FROM process_events ORDER BY id DESC LIMIT 100')])
    @app.get('/metrics')
    def metrics():
        status=measured_status(process_lab.status())
        with database() as db:
            incidents={r['status']:r['n'] for r in db.execute('SELECT status,count(*) n FROM incidents GROUP BY status')}
            total=db.execute('SELECT count(*) n FROM log_batches').fetchone()['n']
        lines=['# TYPE autoheal_process_lab_up gauge',f"autoheal_process_lab_up {int(status['probe_ok'])}",'# TYPE autoheal_process_lab_rss_bytes gauge',f"autoheal_process_lab_rss_bytes {status['rss_bytes']}",'# TYPE autoheal_log_batches gauge',f'autoheal_log_batches {total}']
        if status['probe_latency_ms'] is not None: lines.extend(['# TYPE autoheal_process_probe_latency_seconds gauge',f"autoheal_process_probe_latency_seconds {status['probe_latency_ms']/1000}"])
        if status['measured_latency_score'] is not None:lines.extend(['# TYPE autoheal_measured_latency_score gauge',f"autoheal_measured_latency_score {status['measured_latency_score']}"])
        for state in ('open','approved','resolved'):lines.append(f'autoheal_incidents{{status="{state}"}} {incidents.get(state,0)}')
        return app.response_class('\n'.join(lines)+'\n',mimetype='text/plain')
    @app.get('/api/forecast/model')
    def forecast_report(): return jsonify(forecast_model()[1])
    @app.post('/api/forecast')
    def forecast_route():
        try:
            data = request.get_json(silent=True)
            samples = data.get('samples') if isinstance(data,dict) else None
            if not isinstance(samples,list) or len(samples) != WINDOW: raise ValueError(f'Provide exactly {WINDOW} consecutive samples.')
            validated=[validate_metrics(s) for s in samples]
            result=forecast(validated)
            if os.environ.get('AUTOHEAL_ADVANCED_INFERENCE')=='1':
                from advanced_runtime import predict
                try: result['xgboost']=predict('xgboost',{'features':[[s[k] for k in FEATURES] for s in validated]})
                except Exception: result['xgboost']={'status':'unavailable'}
            return jsonify(result)
        except ValueError as e: return jsonify(error=str(e)),400
    @app.post('/api/logs')
    def log_route():
        try:
            data = request.get_json(silent=True)
            return jsonify(log_triage(data.get('entries') if isinstance(data,dict) else None))
        except ValueError as e: return jsonify(error=str(e)),400
    @app.post('/api/logs/ingest')
    def ingest_logs():
        try:
            data=request.get_json(silent=True)
            summary=log_triage(data.get('entries') if isinstance(data,dict) else None)
        except ValueError as e: return jsonify(error=str(e)),400
        key=request.headers.get('Idempotency-Key')
        if key is not None and not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',key): return jsonify(error='Invalid idempotency key.'),400
        digest=hashlib.sha256(json.dumps(data['entries'],sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
        with database() as db:
            if key:
                reserved=db.execute('INSERT INTO ingestion_keys(request_key,digest,batch_id) VALUES(?,?,NULL) ON CONFLICT(request_key) DO NOTHING',(key,digest))
                if reserved.rowcount==0:
                    existing=db.execute('SELECT * FROM ingestion_keys WHERE request_key=?',(key,)).fetchone()
                    if existing['digest']!=digest: return jsonify(error='Idempotency key reused with different payload.'),409
                    row=db.execute('SELECT * FROM log_batches WHERE id=?',(existing['batch_id'],)).fetchone()
                    return jsonify(id=row['id'],summary=json.loads(row['summary']),duplicate=True),200
            ident=db.insert('INSERT INTO log_batches(received,summary) VALUES(?,?)',(now(),json.dumps(summary)))
            if key: db.execute('UPDATE ingestion_keys SET batch_id=? WHERE request_key=?',(ident,key))
        return jsonify(id=ident,summary=summary),201
    @app.get('/api/logs/batches')
    def log_batches():
        with database() as db:
            return jsonify(batches=[{**dict(r),'summary':json.loads(r['summary'])} for r in db.execute('SELECT * FROM log_batches ORDER BY id DESC LIMIT 30')])
    @app.post('/api/analyze')
    def analyze_route():
        try: return jsonify(analyze(validate_metrics(request.get_json(silent=True)),'observation'))
        except ValueError as e: return jsonify(error=str(e)),400
    @app.post('/api/simulate')
    def simulate():
        data = request.get_json(silent=True)
        scenario = data.get('scenario') if isinstance(data,dict) else None
        if not isinstance(scenario,str) or scenario not in SCENARIOS: return jsonify(error='Unknown simulation scenario.'),400
        return jsonify(analyze(dict(zip(FEATURES, SCENARIOS[scenario][0])),'simulation',scenario))
    def lab_for(db,ident):
        row=db.execute('SELECT * FROM lab_states WHERE incident_id=?',(ident,)).fetchone()
        if row: return row['scenario'],json.loads(row['state'])
        incident=db.execute('SELECT * FROM incidents WHERE id=?',(ident,)).fetchone()
        if not incident or incident['mode'] != 'simulation': return None
        # Existing v1/v2 incidents are migrated to matching sandbox state.
        scenario=next((k for k,v in SCENARIOS.items() if v[1]==incident['title']),None)
        if scenario is None: return None
        from sandbox_service import HEALTHY
        state=HEALTHY.copy() if incident['status']=='resolved' else initial_state(scenario)
        db.execute('INSERT INTO lab_states VALUES(?,?,?) ON CONFLICT(incident_id) DO NOTHING',(ident,scenario,json.dumps(state)))
        persisted=db.execute('SELECT * FROM lab_states WHERE incident_id=?',(ident,)).fetchone()
        return persisted['scenario'],json.loads(persisted['state'])
    @app.get('/api/lab/<int:ident>')
    def lab_health(ident):
        with database() as db: lab=lab_for(db,ident)
        if lab is None: return jsonify(error='No sandbox service for this incident.'),404
        result=probe(lab[1]); return jsonify(result),result['code']
    @app.get('/api/incidents/<int:ident>/plan')
    def plan_route(ident):
        with database() as db: lab=lab_for(db,ident)
        if lab is None: return jsonify(error='No automated repair plan for observations.'),404
        return jsonify(repair_plan(*lab))
    @app.get('/api/assistant/status')
    def assistant_status():
        return jsonify(configured=advisor is not None, model=getattr(advisor,'model',None), mode='advisory-only', topics=['overview','incident','repair'])
    @app.post('/api/assistant')
    def assistant_route():
        if advisor is None: return jsonify(error='Local LLM assistant is not configured.'),503
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or set(data)-{'topic','incident_id'}: return jsonify(error='Select a supported assistant topic.'),400
        topic=data.get('topic')
        if topic=='overview':
            with database() as db:
                counts={r['status']:r['n'] for r in db.execute('SELECT status,count(*) n FROM incidents GROUP BY status')}
                samples=[json.loads(r['payload']) for r in db.execute('SELECT payload FROM samples ORDER BY id DESC LIMIT 6')][::-1]
            evidence={'topic':topic,'incident_counts':counts,'latest_numeric_samples':samples,'scope':'Mixed observation and simulation; do not infer causality.'}
        elif topic=='incident':
            ident=data.get('incident_id')
            if type(ident) is not int or not 1<=ident<=2147483647: return jsonify(error='Provide a valid incident ID.'),400
            with database() as db:
                row=db.execute('SELECT * FROM incidents WHERE id=?',(ident,)).fetchone()
                lab=lab_for(db,ident)
            if row is None: return jsonify(error='Incident not found.'),404
            evidence={'topic':topic,'sample':json.loads(row['sample']),'status':row['status'],'mode':row['mode'],'model_score':row['score'],'plan':repair_plan(*lab) if lab else None}
        elif topic=='repair':
            status=code_repair.status()
            if status['state']=='idle': return jsonify(error='Generate a fixture repair first.'),409
            evidence={'topic':topic,'scenario':status['scenario'],'state':status['state'],'diff':status['diff'],'baseline_tests':status['baseline_tests'],'candidate_tests':status['candidate_tests'],'scope':'Developer-owned fixture only; approval remains mandatory.'}
        else: return jsonify(error='Select overview, incident or repair.'),400
        try:
            result=advisor(evidence)
            if not isinstance(result,str) or not result.strip(): raise ValueError('Empty advice.')
        except Exception:
            return jsonify(error='Local LLM unavailable, busy or returned invalid output.'),502
        return jsonify(advice=result[:3000],model=getattr(advisor,'model',None),topic=topic,source='Local LLM; untrusted advisory text only',requires_approval=True)
    @app.post('/api/incidents/<int:ident>/advice')
    def advice_route(ident):
        if advisor is None: return jsonify(error='Optional local LLM advisor is not configured.'),503
        with database() as db:
            lab=lab_for(db,ident)
            row=db.execute('SELECT * FROM incidents WHERE id=?',(ident,)).fetchone()
        if lab is None or row is None: return jsonify(error='Advice is limited to sandbox incidents.'),404
        # Generated numerical telemetry and plan only; no raw logs or secrets.
        evidence={'sample':json.loads(row['sample']),'plan':repair_plan(*lab),'status':row['status']}
        try:
            result=advisor(evidence)
            if not isinstance(result,str) or not result.strip(): raise ValueError('Empty advice')
        except Exception: return jsonify(error='Local advisor unavailable or returned invalid output.'),502
        return jsonify(advice=result[:3000],source='Optional local LLM; informational only',requires_approval=True)
    @app.post('/api/incidents/<int:ident>/<action>')
    def transition(ident, action):
        if action not in ('approve','recover','rollback-test'): return jsonify(error='Unknown action.'),404
        with database() as db:
            row=db.lock_incident(ident)
            if row is None: return jsonify(error='Incident not found.'),404
            if row['mode'] != 'simulation': return jsonify(error='Recovery is limited to simulated incidents.'),409
            expected, status = ('open','approved') if action=='approve' else ('approved','resolved')
            if row['status'] != expected: return jsonify(error=f'Incident must be {expected}.'),409
            recovery = None
            if action in ('recover','rollback-test'):
                lab=lab_for(db,ident)
                if lab is None: return jsonify(error='No corresponding sandbox state.'),409
                repaired,outcome=execute_plan(*lab,force_failed_validation=action=='rollback-test')
                if not outcome['healthy']:
                    audit(db,ident,'rolled_back','Sandbox health probe failed; previous state restored.')
                    return jsonify(incident_dict(row)),200 if action=='rollback-test' else 409
                db.execute('UPDATE lab_states SET state=? WHERE incident_id=?',(json.dumps(repaired),ident))
                sample=dict(zip(FEATURES,[32.,48.,135.,.4]))
                if model.predict([[sample[k] for k in FEATURES]])[0] != 1:
                    db.execute('UPDATE lab_states SET state=? WHERE incident_id=?',(json.dumps(lab[1]),ident))
                    audit(db,ident,'rolled_back','Synthetic telemetry validation failed; previous state restored.')
                    return jsonify(error='Simulation validation failed.'),409
                recovery=json.dumps(sample)
                db.execute('INSERT INTO samples(time,mode,payload,anomaly) VALUES(?,?,?,?)',(now(),'simulation_recovery',recovery,0))
            db.execute('UPDATE incidents SET status=?, recovery=? WHERE id=?',(status,recovery,ident))
            audit(db,ident,'approved' if action=='approve' else 'recovered','Human approved simulation.' if action=='approve' else 'Isolated service probe passed; synthetic telemetry checked by model. No host changes.')
            return jsonify(incident_dict(db.execute('SELECT * FROM incidents WHERE id=?',(ident,)).fetchone()))
    return app

if __name__ == '__main__':
    password=os.environ.get('AUTOHEAL_PASSWORD')
    create_app(os.environ.get('AUTOHEAL_DB',BASE/'autoheal.db'),operator_password=password,database_url=os.environ.get('AUTOHEAL_DATABASE_URL'),advisor=local_advisor(os.environ.get('AUTOHEAL_OLLAMA_MODEL')),viewer_password=os.environ.get('AUTOHEAL_VIEWER_PASSWORD') or None,collector_password=os.environ.get('AUTOHEAL_COLLECTOR_PASSWORD') or None).run(host='127.0.0.1',port=5050,debug=False)

