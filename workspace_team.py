"""Workspace invitation and membership storage."""
import hashlib
import re
import secrets
import time

def initialize(store):
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS workspace_members (username TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, role TEXT NOT NULL, revoked INTEGER NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS workspace_invites (digest TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, role TEXT NOT NULL, expires BIGINT NOT NULL, used INTEGER NOT NULL)')

def token_hash(token):return hashlib.sha256(token.encode()).hexdigest()

def join(store,username,salt,password_hash,token):
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',token):return False
    try:
        with store.connect() as db:
            row=db.execute('SELECT * FROM workspace_invites WHERE digest=?',(token_hash(token),)).fetchone()
            if not row:raise ValueError()
            w=row['workspace_id']
            if db.execute('UPDATE workspace_accounts SET workspace_name=workspace_name WHERE workspace_id=?',(w,)).rowcount!=1:raise ValueError()
            if db.execute('SELECT count(*) n FROM workspace_members WHERE workspace_id=? AND revoked=0',(w,)).fetchone()['n']>=10:raise ValueError()
            if db.execute('UPDATE workspace_invites SET used=1 WHERE digest=? AND used=0 AND expires>?',(token_hash(token),int(time.time()))).rowcount!=1:raise ValueError()
            if db.execute('INSERT INTO web_users VALUES(?,?,?) ON CONFLICT(username) DO NOTHING',(username,salt,password_hash)).rowcount!=1:raise ValueError()
            db.execute('INSERT INTO workspace_members VALUES(?,?,?,0)',(username,w,row['role']))
        return True
    except ValueError:return False

def register_team_routes(router,request,jsonify,store,g,wid,locked,audit,limited):
    def owner():return bool(wid() and ':member:' not in g.role)
    def error(msg,status):return jsonify(error=msg),status
    @router.get('/api/workspace/team')
    def team_list():
        if not owner():return error('Owner access required.',403)
        with store.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT username,role,revoked FROM workspace_members WHERE workspace_id=? ORDER BY username',(wid(),))]
        return jsonify(members=rows)
    @router.post('/api/workspace/team/invite')
    def team_invite():
        w=wid()
        if not owner():return error('Owner access required.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'role'} or p['role'] not in ('viewer','operator'):return error('Invalid member role.',400)
        token=secrets.token_urlsafe(32);now=int(time.time())
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            db.execute('DELETE FROM workspace_invites WHERE workspace_id=? AND (expires<=? OR used=1)',(w,now))
            if db.execute('SELECT count(*) n FROM workspace_invites WHERE workspace_id=?',(w,)).fetchone()['n']>=10:return error('Invite limit reached.',409)
            db.execute('INSERT INTO workspace_invites VALUES(?,?,?,?,0)',(token_hash(token),w,p['role'],now+900))
            audit(db,w,'member_invited',p['role'])
        return jsonify(invite=token,expires_in=900),201
    @router.post('/api/workspace/team/revoke')
    def team_revoke():
        w=wid()
        if not owner():return error('Owner access required.',403)
        if limited(w):return error('Too many requests.',429)
        p=request.get_json()
        if not isinstance(p,dict) or set(p)!={'username'} or not isinstance(p['username'],str):return error('Invalid username.',400)
        with store.connect() as db:
            if not locked(db,w):return error('Workspace not found.',404)
            if db.execute('UPDATE workspace_members SET revoked=1 WHERE username=? AND workspace_id=? AND revoked=0',(p['username'],w)).rowcount!=1:return error('Member not found.',404)
            audit(db,w,'member_revoked',p['username'])
        return jsonify(status='revoked')

