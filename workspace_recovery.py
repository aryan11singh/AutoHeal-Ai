"""Tenant-scoped, expiring recovery jobs. No remote command or target input."""
import hashlib
import hmac
import secrets
import time
import re
import os
from security_controls import WindowLimiter

ID=re.compile(r'[0-9a-f]{32}')
KEY=re.compile(r'ah_[A-Za-z0-9_-]{43}')
LEASE=re.compile(r'[A-Za-z0-9_-]{43}')
OUTCOMES={'succeeded','failed','rolled_back','unknown'}

def digest(value):return hashlib.sha256(value.encode()).hexdigest()

def register_recovery_routes(router,request,jsonify,store,wid,locked,audit,limited,role):
    with store.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS workspace_recovery_jobs (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, server_id TEXT NOT NULL,
            action TEXT NOT NULL, status TEXT NOT NULL, created BIGINT NOT NULL,
            expires BIGINT NOT NULL, lease_hash TEXT, lease_expires BIGINT)""")
        db.execute('CREATE INDEX IF NOT EXISTS recovery_jobs_scope ON workspace_recovery_jobs(workspace_id,server_id,created)')
        db.execute('CREATE TABLE IF NOT EXISTS workspace_recovery_policies (workspace_id TEXT NOT NULL, server_id TEXT NOT NULL, enabled INTEGER NOT NULL, cooldown_seconds INTEGER NOT NULL, PRIMARY KEY(workspace_id,server_id))')
    polls=WindowLimiter(15,60)
    enabled=os.getenv("AUTOHEAL_REMOTE_RECOVERY")=="1"
    def authorized():return enabled and role().endswith(":mfa") and ":member:" not in role()
    def error(message,status):return jsonify(error=message),status
    def expire(db,w):
        now=int(time.time())
        for status,until,replacement in [('proposed','expires','expired'),('approved','expires','expired'),('claimed','lease_expires','unknown')]:
            db.execute('UPDATE workspace_recovery_jobs SET status=? WHERE workspace_id=? AND status=? AND '+until+'<=?',(replacement,w,status,now))
    def agent_identity(db):
        hdr=request.headers.get('authorization','')
        key=hdr[7:] if hdr.startswith('Bearer ') else ''
        if not KEY.fullmatch(key):return None
        row=db.execute('SELECT id,workspace_id FROM workspace_servers WHERE key_hash=? AND revoked=0',(digest(key),)).fetchone()
        if not row or not locked(db,row['workspace_id']):return None
        return db.execute('SELECT id,workspace_id FROM workspace_servers WHERE key_hash=? AND revoked=0',(digest(key),)).fetchone()
    @router.get('/api/workspace/recovery/jobs')
    def recovery_jobs():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            expire(db,w)
            rows=[dict(r) for r in db.execute('SELECT id,server_id,action,status,created,expires FROM workspace_recovery_jobs WHERE workspace_id=? ORDER BY created DESC,id DESC LIMIT 200',(w,))]
        return jsonify(jobs=rows)
    @router.get('/api/workspace/recovery/policy')
    def recovery_policy():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        with store.connect() as db:
            policies=[dict(r) for r in db.execute('SELECT server_id,enabled,cooldown_seconds FROM workspace_recovery_policies WHERE workspace_id=?',(w,))]
        return jsonify(policies=policies)
    @router.post('/api/workspace/recovery/policy')
    def set_policy():
        w=wid()
        if not w or not authorized():return error('Remote recovery requires enabled service and MFA owner session.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'server_id','enabled','cooldown_seconds'} or not isinstance(p['server_id'],str) or not ID.fullmatch(p['server_id']) or type(p['enabled']) is not bool or type(p['cooldown_seconds']) is not int or not 0<=p['cooldown_seconds']<=3600:return error('Invalid recovery policy.',400)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            if not db.execute('SELECT id FROM workspace_servers WHERE id=? AND workspace_id=? AND revoked=0',(p['server_id'],w)).fetchone():return error('Server not found.',404)
            expire(db,w)
            if db.execute("SELECT id FROM workspace_recovery_jobs WHERE workspace_id=? AND server_id=? AND status='claimed'",(w,p['server_id'])).fetchone():return error('Wait for running recovery to finish.',409)
            db.execute('INSERT INTO workspace_recovery_policies VALUES(?,?,?,?) ON CONFLICT(workspace_id,server_id) DO UPDATE SET enabled=excluded.enabled,cooldown_seconds=excluded.cooldown_seconds',(w,p['server_id'],int(p['enabled']),p['cooldown_seconds']))
            db.execute("UPDATE workspace_recovery_jobs SET status='expired' WHERE workspace_id=? AND server_id=? AND status IN ('proposed','approved')",(w,p['server_id']))
            audit(db,w,'recovery_policy_updated','Recovery policy updated for '+p['server_id'])
        return jsonify(status='updated')
    @router.post('/api/workspace/recovery/jobs')
    def propose():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        if not authorized():return error('Remote recovery requires enabled service and MFA owner session.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'server_id','action'} or not isinstance(p['server_id'],str) or not ID.fullmatch(p['server_id']) or p['action']!='restart':
            return error('Select a registered server and restart action.',400)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            server=db.execute('SELECT id FROM workspace_servers WHERE id=? AND workspace_id=? AND revoked=0',(p['server_id'],w)).fetchone()
            if not server:return error('Server not found.',404)
            expire(db,w)
            policy=db.execute('SELECT enabled,cooldown_seconds FROM workspace_recovery_policies WHERE workspace_id=? AND server_id=?',(w,server['id'])).fetchone()
            if policy:
                if not policy['enabled']:return error('Recovery disabled by server policy.',409)
                if policy['cooldown_seconds'] and db.execute("SELECT id FROM workspace_recovery_jobs WHERE workspace_id=? AND server_id=? AND status='succeeded' AND created>?",(w,server['id'],int(time.time())-policy['cooldown_seconds'])).fetchone():return error('Recovery cooldown is active.',409)
            if db.execute("SELECT id FROM workspace_recovery_jobs WHERE workspace_id=? AND server_id=? AND status IN ('proposed','approved','claimed','unknown','rolled_back')",(w,server['id'])).fetchone():
                return error('Active, unknown, or rolled-back execution requires administrator investigation and re-enrollment.',409)
            if db.execute('SELECT count(*) n FROM workspace_recovery_jobs WHERE workspace_id=?',(w,)).fetchone()['n']>=200:return error('Job history limit reached.',409)
            now=int(time.time()); ident=secrets.token_hex(16)
            db.execute('INSERT INTO workspace_recovery_jobs VALUES(?,?,?,?,?,?,?,?,?)',(ident,w,server['id'],'restart','proposed',now,now+120,None,None))
            audit(db,w,'remote_proposed','Restart request '+ident)
        return jsonify(id=ident,status='proposed'),201
    @router.post('/api/workspace/recovery/jobs/<ident>/approve')
    def approve_job(ident):
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        if not authorized():return error('Remote recovery requires enabled service and MFA owner session.',403)
        if limited(w):return error('Too many requests.',429)
        if not ID.fullmatch(ident):return error('Job not found.',404)
        if request.get_json()!={}:return error('Unexpected approval fields.',400)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            expire(db,w)
            row=db.execute('SELECT * FROM workspace_recovery_jobs WHERE id=? AND workspace_id=?',(ident,w)).fetchone()
            if not row:return error('Job not found.',404)
            if row['status']!='proposed' or not db.execute('SELECT id FROM workspace_servers WHERE id=? AND workspace_id=? AND revoked=0',(row['server_id'],w)).fetchone():return error('Job not pending or server revoked.',409)
            db.execute("UPDATE workspace_recovery_jobs SET status='approved',expires=? WHERE id=? AND workspace_id=?",(int(time.time())+120,ident,w))
            audit(db,w,'remote_approved','Restart approved '+ident)
        return jsonify(status='approved')
    @router.post('/api/workspace/recovery/claim')
    def claim_job():
        if not enabled:return error('Remote recovery disabled.',403)
        if request.get_json()!={}:return error('Unexpected claim fields.',400)
        with store.connect() as db:
            server=agent_identity(db)
            if not server:return error('Valid server key required.',401)
            w,s=server['workspace_id'],server['id']
            if polls.hit(s) is not None:return error('Polling limit reached.',429)
            expire(db,w)
            row=db.execute("SELECT id,action,expires FROM workspace_recovery_jobs WHERE workspace_id=? AND server_id=? AND status='approved' ORDER BY created,id LIMIT 1",(w,s)).fetchone()
            if not row:return jsonify(job=None)
            lease=secrets.token_urlsafe(32)
            db.execute("UPDATE workspace_recovery_jobs SET status='claimed',lease_hash=?,lease_expires=? WHERE id=? AND workspace_id=?",(digest(lease),int(time.time())+180,row['id'],w))
            audit(db,w,'remote_claimed','Agent claimed '+row['id'])
        return jsonify(job={**dict(row),'lease':lease})
    @router.post('/api/workspace/recovery/result')
    def report_job():
        if not enabled:return error('Remote recovery disabled.',403)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'id','lease','outcome'} or any(not isinstance(p[k],str) for k in p) or not ID.fullmatch(p['id']) or p['outcome'] not in OUTCOMES:return error('Invalid result.',400)
        with store.connect() as db:
            server=agent_identity(db)
            if not server:return error('Valid server key required.',401)
            w,s=server['workspace_id'],server['id']
            expire(db,w)
            row=db.execute('SELECT status,lease_hash FROM workspace_recovery_jobs WHERE id=? AND workspace_id=? AND server_id=?',(p['id'],w,s)).fetchone()
            if not row:return error('Job not found.',404)
            if row['status']!='claimed' or not LEASE.fullmatch(p['lease']) or not hmac.compare_digest(row['lease_hash'] or '',digest(p['lease'])):return error('Job lease invalid or no longer active.',409)
            db.execute('UPDATE workspace_recovery_jobs SET status=?,lease_hash=NULL WHERE id=? AND workspace_id=?',(p['outcome'],p['id'],w))
            audit(db,w,'remote_'+p['outcome'],'Agent-reported result '+p['id'])
        return jsonify(status=p['outcome'])

