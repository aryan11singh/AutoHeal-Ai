"""Workspace account recovery codes; only hashes are retained."""
import hashlib
import hmac
import re
import secrets

CODE=re.compile(r'[A-Za-z0-9_-]{32}')
NAME=re.compile(r'[a-z0-9][a-z0-9_.-]{2,63}')

def initialize(store):
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS workspace_recovery_codes (username TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(username,digest))')

def principal(db,role):
    parts=role.split(':')
    if len(parts)<2 or parts[0]!='workspace':return None
    w=parts[1]
    if ':member:' in role:
        row=db.execute('SELECT u.username,u.salt,u.password_hash FROM web_users u JOIN workspace_members m ON m.username=u.username WHERE m.workspace_id=? AND m.username=? AND m.revoked=0',(w,parts[3])).fetchone()
    else:
        row=db.execute('SELECT u.username,u.salt,u.password_hash FROM web_users u JOIN workspace_accounts a ON a.username=u.username WHERE a.workspace_id=?',(w,)).fetchone()
    return row

def mfa_session(role):
    parts=role.split(':')
    return (len(parts)==3 and parts[2]=='mfa') or (len(parts)==6 and parts[2]=='member' and parts[4]=='mfa')

def digest(code):return hashlib.sha256(code.encode()).hexdigest()

def issue_codes(store,role,password,hash_password):
    if not mfa_session(role) or not isinstance(password,str) or not 12<=len(password)<=256:return None
    with store.connect() as db:
        row=principal(db,role)
        if not row:return None
        name=row['username']
        # Serialize generation and reset on the account row, recheck credential under lock.
        db.execute('UPDATE web_users SET salt=salt WHERE username=?',(name,))
        row=principal(db,role)
        if not row or not hmac.compare_digest(hash_password(password,row['salt']),row['password_hash']):return None
        active=db.execute('SELECT active FROM workspace_mfa WHERE username=?',(name,)).fetchone()
        if not active or not active['active']:return None
        codes=[secrets.token_urlsafe(24) for _ in range(8)]
        db.execute('DELETE FROM workspace_recovery_codes WHERE username=?',(name,))
        for code in codes:db.execute('INSERT INTO workspace_recovery_codes VALUES(?,?)',(name,digest(code)))
        return codes

def reset_account(store,name,code,password,hash_password):
    if not isinstance(name,str) or not NAME.fullmatch(name) or not isinstance(code,str) or not CODE.fullmatch(code) or not isinstance(password,str) or not 12<=len(password)<=256:return False
    with store.connect() as db:
        if db.execute('UPDATE web_users SET salt=salt WHERE username=?',(name,)).rowcount!=1:return False
        owner=db.execute('SELECT workspace_id FROM workspace_accounts WHERE username=?',(name,)).fetchone()
        member=db.execute('SELECT workspace_id FROM workspace_members WHERE username=? AND revoked=0',(name,)).fetchone()
        if not owner and not member:return False
        if not db.execute('SELECT digest FROM workspace_recovery_codes WHERE username=? AND digest=?',(name,digest(code))).fetchone():return False
        salt=secrets.token_hex(16)
        db.execute('UPDATE web_users SET salt=?,password_hash=? WHERE username=?',(salt,hash_password(password,salt),name))
        db.execute('DELETE FROM workspace_recovery_codes WHERE username=?',(name,))
        db.execute('DELETE FROM workspace_mfa WHERE username=?',(name,))
        return True
