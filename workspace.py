"""Private operator workspaces. Every tenant query uses the authenticated workspace id."""
import hashlib
import os
import json
import re
import secrets
from storage import Store
from security_controls import WindowLimiter
from workspace_security import mfa_session
from app import BASE, SCENARIOS, FEATURES, now, trained_model, validate_metrics, diagnosis
from intelligence import log_triage
from sandbox_service import initial_state, repair_plan, execute_plan

ID = re.compile(r'[0-9a-f]{32}')
KEY = re.compile(r'ah_[A-Za-z0-9_-]{43}')
SCHEMA = (
    'CREATE TABLE IF NOT EXISTS workspace_servers (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, name TEXT NOT NULL, key_hash TEXT UNIQUE NOT NULL, revoked INTEGER NOT NULL, created TEXT NOT NULL, last_seen TEXT)',
    'CREATE TABLE IF NOT EXISTS workspace_samples (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, server_id TEXT, received TEXT NOT NULL, payload TEXT NOT NULL, anomaly INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS workspace_incidents (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, server_id TEXT, created TEXT NOT NULL, title TEXT NOT NULL, recommendation TEXT NOT NULL, status TEXT NOT NULL, scenario TEXT, state TEXT)',
    'CREATE TABLE IF NOT EXISTS workspace_audit (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, received TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS workspace_log_batches (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, received TEXT NOT NULL, summary TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS workspace_logs_scope ON workspace_log_batches(workspace_id, received)',
    'CREATE INDEX IF NOT EXISTS workspace_samples_scope ON workspace_samples(workspace_id, received)',
    'CREATE INDEX IF NOT EXISTS workspace_incidents_scope ON workspace_incidents(workspace_id, created)',
    'CREATE INDEX IF NOT EXISTS workspace_audit_scope ON workspace_audit(workspace_id, received)',
    'CREATE INDEX IF NOT EXISTS workspace_servers_scope ON workspace_servers(workspace_id)'
)


def new_id():
    return secrets.token_hex(16)


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def register_workspace_routes(router, request, g, jsonify, file_response, db_path, database_url, advisor=None):
    store = Store(db_path, database_url)
    model, report = trained_model()
    writes = WindowLimiter(30, 60)
    ingestion = WindowLimiter(3, 60)
    narration_limit = WindowLimiter(2, 60)
    investigation_limit = WindowLimiter(12, 60)
    with store.connect() as db:
        for statement in SCHEMA:
            db.execute(statement)

    def wid():
        role = g.role
        if role.startswith('workspace:') and ID.fullmatch(role.split(':')[1]):
            return role.split(':')[1]
        return None

    def error(message, status):
        return jsonify(error=message), status

    def locked(db, workspace):
        # Serialization per workspace for limits and incident transitions.
        return db.execute('UPDATE workspace_accounts SET workspace_name=workspace_name WHERE workspace_id=?',(workspace,)).rowcount == 1

    def audit(db, workspace, action, detail):
        db.execute('INSERT INTO workspace_audit VALUES(?,?,?,?,?)',(new_id(),workspace,now(),action,detail))
        db.execute('DELETE FROM workspace_audit WHERE workspace_id=? AND id IN (SELECT id FROM workspace_audit WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 10000 OFFSET 500)',(workspace,workspace))

    def limited(workspace):
        return writes.hit(workspace) is not None

    def sample(db, workspace, server, values, scenario=None):
        vector = [[values[k] for k in FEATURES]]
        anomaly = bool(model.predict(vector)[0] == -1)
        score = round(float(model.decision_function(vector)[0]),4)
        db.execute('INSERT INTO workspace_samples VALUES(?,?,?,?,?,?)',(new_id(),workspace,server,now(),json.dumps(values),int(anomaly)))
        db.execute('DELETE FROM workspace_samples WHERE workspace_id=? AND id IN (SELECT id FROM workspace_samples WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 10000 OFFSET 1000)',(workspace,workspace))
        incident_id = None
        if anomaly or scenario:
            n=db.execute('SELECT count(*) n FROM workspace_incidents WHERE workspace_id=?',(workspace,)).fetchone()['n']
            if n<200:
                title, recommendation = SCENARIOS[scenario][1:] if scenario else diagnosis(values)
                if not scenario: recommendation = 'Investigate the monitored service metrics and logs. Remote recovery is unavailable.'
                incident_id = new_id()
                state = json.dumps(initial_state(scenario)) if scenario else None
                db.execute('INSERT INTO workspace_incidents VALUES(?,?,?,?,?,?,?,?,?)',(incident_id,workspace,server,now(),title,recommendation,'open',scenario,state))
                audit(db,workspace,'detected',title)
        return {'anomaly':anomaly,'score':score,'incident_id':incident_id,'incident_limit_reached':bool((anomaly or scenario) and not incident_id)}

    @router.get('/workspace/')
    def workspace_page():
        if not wid():return error('Workspace sign-in required.',403)
        return file_response(router.static_folder,'workspace.html')

    @router.get('/workspace/agent')
    def agent_download():
        if not wid():return error('Workspace sign-in required.',403)
        return file_response(str(BASE),'workspace_agent.py')

    @router.get('/api/workspace/overview')
    def overview():
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            account=db.execute('SELECT username,workspace_name FROM workspace_accounts WHERE workspace_id=?',(workspace,)).fetchone()
            if not account:return error('Workspace not found.',404)
            servers=[dict(r) for r in db.execute('SELECT id,name,revoked,created,last_seen FROM workspace_servers WHERE workspace_id=? ORDER BY created DESC,id DESC',(workspace,))]
            samples=[{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('SELECT id,server_id,received,payload,anomaly FROM workspace_samples WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 50',(workspace,))]
            incidents=[dict(r) for r in db.execute('SELECT id,server_id,created,title,recommendation,status,scenario FROM workspace_incidents WHERE workspace_id=? ORDER BY created DESC,id DESC LIMIT 200',(workspace,))]
            history=[dict(r) for r in db.execute('SELECT received,action,detail FROM workspace_audit WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 50',(workspace,))]
            logs=[{**dict(r),'summary':json.loads(r['summary'])} for r in db.execute('SELECT received,summary FROM workspace_log_batches WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 30',(workspace,))]
        return jsonify(is_owner=':member:' not in g.role,mfa_verified=mfa_session(g.role),remote_enabled=os.getenv('AUTOHEAL_REMOTE_RECOVERY')=='1',logs=logs,workspace=account['workspace_name'],username=g.role.split(':')[3] if ':member:' in g.role else account['username'],role=g.role.split(':')[-1] if ':member:' in g.role else 'operator',servers=servers,samples=samples,incidents=incidents,audit=history,model=report)

    @router.post('/api/workspace/servers')
    def create_server():
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if limited(workspace):return error('Too many requests.',429)
        payload=request.get_json()
        name=payload.get('name','').strip() if isinstance(payload,dict) and set(payload)=={'name'} and isinstance(payload['name'],str) else ''
        if not name or len(name)>80 or any(ord(c)<32 for c in name):return error('Enter a valid server name.',400)
        key='ah_'+secrets.token_urlsafe(32)
        ident=new_id()
        with store.connect() as db:
            if not locked(db,workspace):return error('Workspace not found.',404)
            if db.execute('SELECT count(*) n FROM workspace_servers WHERE workspace_id=?',(workspace,)).fetchone()['n']>=10:return error('Demo limit: 10 registered server records.',409)
            db.execute('INSERT INTO workspace_servers VALUES(?,?,?,?,?,?,?)',(ident,workspace,name,digest(key),0,now(),None))
            audit(db,workspace,'server_registered',name)
        return jsonify(id=ident,name=name,api_key=key),201

    @router.post('/api/workspace/servers/<ident>/revoke')
    def revoke_server(ident):
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if limited(workspace):return error('Too many requests.',429)
        if not ID.fullmatch(ident):return error('Server not found.',404)
        with store.connect() as db:
            locked(db,workspace)
            row=db.execute('SELECT name FROM workspace_servers WHERE id=? AND workspace_id=?',(ident,workspace)).fetchone()
            if not row:return error('Server not found.',404)
            db.execute('UPDATE workspace_servers SET revoked=1 WHERE id=? AND workspace_id=?',(ident,workspace))
            audit(db,workspace,'key_revoked',row['name'])
        return jsonify(status='revoked')

    @router.post('/api/workspace/servers/<ident>/rotate')
    def rotate_server(ident):
        w=wid()
        if not w or ':member:' in g.role:return error('Owner access required.',403)
        if not ID.fullmatch(ident):return error('Server not found.',404)
        if limited(w):return error('Too many requests.',429)
        if request.get_json()!={}:return error('Unexpected fields.',400)
        key='ah_'+secrets.token_urlsafe(32)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            row=db.execute('SELECT name FROM workspace_servers WHERE id=? AND workspace_id=? AND revoked=0',(ident,w)).fetchone()
            if not row:return error('Server not found.',404)
            if db.execute("SELECT id FROM workspace_recovery_jobs WHERE workspace_id=? AND server_id=? AND status IN ('proposed','approved','claimed')",(w,ident)).fetchone():return error('Resolve pending recovery jobs before rotating this key.',409)
            db.execute('UPDATE workspace_servers SET key_hash=?,last_seen=NULL WHERE id=? AND workspace_id=?',(digest(key),ident,w))
            audit(db,w,'key_rotated',row['name'])
        return jsonify(id=ident,name=row['name'],api_key=key)

    @router.post('/api/workspace/telemetry')
    def telemetry():
        header=request.headers.get('authorization','')
        key=header[7:] if header.startswith('Bearer ') else ''
        if not KEY.fullmatch(key):return error('Valid server key required.',401)
        payload=request.get_json()
        try:
            if not isinstance(payload,dict) or set(payload)!=set(FEATURES):raise ValueError('Provide only numeric CPU, memory, latency and errors.')
            values=validate_metrics(payload)
        except ValueError as exc:return error(str(exc),400)
        with store.connect() as db:
            row=db.execute('SELECT id,workspace_id FROM workspace_servers WHERE key_hash=? AND revoked=0',(digest(key),)).fetchone()
            if not row:return error('Valid server key required.',401)
            workspace=row['workspace_id']; server=row['id']
            if ingestion.hit(server) is not None:return error('Telemetry rate limit reached.',429)
            if not locked(db,workspace):return error('Valid server key required.',401)
            active=db.execute('SELECT id FROM workspace_servers WHERE id=? AND workspace_id=? AND key_hash=? AND revoked=0',(server,workspace,digest(key))).fetchone()
            if not active:return error('Valid server key required.',401)
            result=sample(db,workspace,server,values)
            db.execute('UPDATE workspace_servers SET last_seen=? WHERE id=? AND workspace_id=?',(now(),server,workspace))
        return jsonify(**result),201

    @router.post('/api/workspace/logs')
    def log_analysis():
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if limited(workspace):return error('Too many requests.',429)
        payload=request.get_json()
        try:
            if not isinstance(payload,dict) or set(payload)!={'entries'}:raise ValueError('Provide structured log entries.')
            summary=log_triage(payload['entries'])
        except ValueError as exc:return error(str(exc),400)
        with store.connect() as db:
            if not locked(db,workspace):return error('Workspace not found.',404)
            db.execute('INSERT INTO workspace_log_batches VALUES(?,?,?,?)',(new_id(),workspace,now(),json.dumps(summary)))
            db.execute('DELETE FROM workspace_log_batches WHERE workspace_id=? AND id IN (SELECT id FROM workspace_log_batches WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 10000 OFFSET 100)',(workspace,workspace))
            audit(db,workspace,'logs_analyzed','Structured log summary stored.')
        return jsonify(summary=summary),201

    @router.post('/api/workspace/simulate')
    def simulate():
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if limited(workspace):return error('Too many requests.',429)
        payload=request.get_json()
        scenario=payload.get('scenario') if isinstance(payload,dict) and set(payload)=={'scenario'} else None
        if not isinstance(scenario,str) or scenario not in SCENARIOS:return error('Choose a known simulation.',400)
        with store.connect() as db:
            if not locked(db,workspace):return error('Workspace not found.',404)
            result=sample(db,workspace,None,dict(zip(FEATURES,SCENARIOS[scenario][0])),scenario)
        return jsonify(**result),201

    @router.get('/api/workspace/incidents/<ident>/plan')
    def plan(ident):
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            row=db.execute('SELECT scenario,state FROM workspace_incidents WHERE id=? AND workspace_id=?',(ident,workspace)).fetchone()
        if not row:return error('Incident not found.',404)
        if not row['scenario']:return error('Live observations have no automatic repair plan.',409)
        return jsonify(repair_plan(row['scenario'],json.loads(row['state'])))

    @router.get('/api/workspace/intelligence')
    def intelligence():
        from workspace_intelligence import correlate
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT id,server_id,created,title,status,scenario FROM workspace_incidents WHERE workspace_id=? ORDER BY created DESC,id DESC LIMIT 200',(workspace,))]
        return jsonify(groups=correlate(rows),note='Advisory grouping of open real-server alerts with the same title in a ten-minute window; no incident is merged or closed.')

    @router.get('/api/workspace/incidents/<ident>/investigation')
    def investigation(ident):
        from workspace_intelligence import investigate,postmortem,narrate
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if not ID.fullmatch(ident):return error('Incident not found.',404)
        if investigation_limit.hit(workspace) is not None:return error('Investigation rate limit reached. Try again shortly.',429)
        with store.connect() as db:
            incident=db.execute('SELECT id,server_id,created,title,recommendation,status,scenario FROM workspace_incidents WHERE id=? AND workspace_id=?',(ident,workspace)).fetchone()
            if not incident:return error('Incident not found.',404)
            incident=dict(incident)
            samples=[{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('SELECT id,server_id,received,payload,anomaly FROM workspace_samples WHERE workspace_id=? AND server_id=? AND received<=? ORDER BY received DESC,id DESC LIMIT 50',(workspace,incident['server_id'],incident['created']))] if incident['server_id'] and not incident['scenario'] else []
            logs=[{**dict(r),'summary':json.loads(r['summary'])} for r in db.execute('SELECT received,summary FROM workspace_log_batches WHERE workspace_id=? AND received<=? ORDER BY received DESC,id DESC LIMIT 30',(workspace,incident['created']))]
        result=investigate(incident,samples,logs,model)
        if advisor is not None and os.getenv('AUTOHEAL_WORKSPACE_LLM')=='1':
            result['narration']=dict(status='rate_limited') if narration_limit.hit(workspace) is not None else narrate(result,advisor)
        else:result['narration']=narrate(result,None)
        return jsonify(investigation=result,postmortem=postmortem(incident,result))

    @router.post('/api/workspace/incidents/<ident>/<action>')
    def transition(ident,action):
        workspace=wid()
        if not workspace:return error('Workspace sign-in required.',403)
        if limited(workspace):return error('Too many requests.',429)
        if action not in ('approve','recover','rollback-test'):return error('Unknown action.',404)
        with store.connect() as db:
            locked(db,workspace)
            row=db.execute('SELECT * FROM workspace_incidents WHERE id=? AND workspace_id=?',(ident,workspace)).fetchone()
            if not row:return error('Incident not found.',404)
            if not row['scenario']:return error('Recovery is limited to isolated simulations.',409)
            expected='open' if action=='approve' else 'approved'
            if row['status']!=expected:return error('Incident must be '+expected+'.',409)
            if action=='approve':
                db.execute('UPDATE workspace_incidents SET status=? WHERE id=? AND workspace_id=?',('approved',ident,workspace))
                audit(db,workspace,'approved',row['title'])
                return jsonify(status='approved')
            state, outcome=execute_plan(row['scenario'],json.loads(row['state']),force_failed_validation=action=='rollback-test')
            if not outcome['healthy']:
                audit(db,workspace,'rolled_back',row['title'])
                return jsonify(status='rolled_back',probe=outcome),200 if action=='rollback-test' else 409
            db.execute('UPDATE workspace_incidents SET status=?,state=? WHERE id=? AND workspace_id=?',('resolved',json.dumps(state),ident,workspace))
            audit(db,workspace,'recovered',row['title'])
            return jsonify(status='resolved',probe=outcome)

    from workspace_team import register_team_routes
    register_team_routes(router,request,jsonify,store,g,wid,locked,audit,limited)
    from workspace_mfa import MFA
    from web_auth import hash_password
    import hmac
    mfa=MFA(store)
    from workspace_security import principal, issue_codes, mfa_session
    def mfa_principal(password):
        w=wid()
        if not w or not isinstance(password,str) or not 12<=len(password)<=256:return None
        with store.connect() as db:
            row=principal(db,g.role)
        return row if row and hmac.compare_digest(row['password_hash'],hash_password(password,row['salt'])) else None
    @router.get('/api/workspace/mfa/status')
    def mfa_status():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            row=principal(db,g.role)
        return jsonify(available=bool(mfa.cipher),enabled=bool(row and mfa.active(row['username'])),verified=mfa_session(g.role))
    @router.post('/api/workspace/mfa/start')
    def mfa_start():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        name=mfa_principal(p.get('password')) if isinstance(p,dict) and set(p)=={'password'} else None
        if not name:return error('Invalid password.',403)
        secret=mfa.prepare(name['username'],expected_hash=name['password_hash'])
        if not secret:return error('MFA unavailable or already enabled.',409)
        return jsonify(secret=secret)
    @router.post('/api/workspace/mfa/confirm')
    def mfa_confirm():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        name=mfa_principal(p.get('password')) if isinstance(p,dict) and set(p)=={'password','code'} else None
        if not name or not mfa.verify(name['username'],p['code'],enroll=True,expected_hash=name['password_hash']):return error('Invalid or expired MFA proof.',403)
        return jsonify(enabled=True,sign_in_again=True)
    @router.post('/api/workspace/security/recovery-codes')
    def recovery_codes():
        w=wid()
        if not w or not mfa_session(g.role):return error('MFA verified sign-in required.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'password'}:return error('Current password required.',400)
        codes=issue_codes(store,g.role,p['password'],hash_password)
        if not codes:return error('Invalid password or MFA session.',403)
        with store.connect() as db:
            if locked(db,w):audit(db,w,'recovery_codes_rotated','Account recovery codes generated.')
        return jsonify(codes=codes)
    from workspace_operations import register_operations_routes
    register_operations_routes(router,request,jsonify,store,wid,locked,audit)
    from workspace_recovery import register_recovery_routes
    register_recovery_routes(router,request,jsonify,store,wid,locked,audit,limited,lambda:g.role)
