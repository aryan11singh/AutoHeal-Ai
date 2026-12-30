"""Opt-in TOTP for workspace accounts with encrypted secrets and replay protection."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time
from cryptography.fernet import Fernet, InvalidToken

def totp(secret,step):
    key=base64.b32decode(secret+'='*((-len(secret))%8))
    digest=hmac.new(key,struct.pack('>Q',step),hashlib.sha1).digest()
    offset=digest[-1]&15
    return str((int.from_bytes(digest[offset:offset+4],'big')&0x7fffffff)%1000000).zfill(6)

class MFA:
    def __init__(self,store):
        self.store=store
        key=os.getenv('AUTOHEAL_MFA_KEY')
        self.cipher=Fernet(key.encode()) if key else None
        with store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS workspace_mfa (username TEXT PRIMARY KEY, secret TEXT NOT NULL, active INTEGER NOT NULL, expires BIGINT NOT NULL, last_step BIGINT NOT NULL)')
    def active(self,username):
        with self.store.connect() as db:
            row=db.execute('SELECT active FROM workspace_mfa WHERE username=?',(username,)).fetchone()
            return bool(row and row['active'])
    def _credential_current(self,db,username,expected_hash):
        if expected_hash is None:return True
        db.execute("UPDATE web_users SET salt=salt WHERE username=?",(username,))
        row=db.execute("SELECT password_hash FROM web_users WHERE username=?",(username,)).fetchone()
        return bool(row and hmac.compare_digest(row["password_hash"],expected_hash))
    def prepare(self,username,expected_hash=None):
        if not self.cipher:return None
        secret=base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
        encrypted=self.cipher.encrypt(secret.encode()).decode()
        with self.store.connect() as db:
            if not self._credential_current(db,username,expected_hash):return None
            added=db.execute('INSERT INTO workspace_mfa VALUES(?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET secret=excluded.secret,expires=excluded.expires,last_step=-1 WHERE workspace_mfa.active=0',(username,encrypted,0,int(time.time())+600,-1)).rowcount
            return secret if added else None
    def verify(self,username,code,enroll=False,expected_hash=None):
        if not self.cipher or not isinstance(code,str) or not re.fullmatch(r'[0-9]{6}',code):return False
        with self.store.connect() as db:
            if not self._credential_current(db,username,expected_hash):return False
            row=db.execute('SELECT * FROM workspace_mfa WHERE username=?',(username,)).fetchone()
            if not row or bool(row['active'])==enroll or (enroll and row['expires']<=time.time()):return False
            try:secret=self.cipher.decrypt(row['secret'].encode()).decode()
            except (InvalidToken,ValueError):return False
            step=int(time.time())//30
            matched=next((s for s in (step-1,step,step+1) if s>row['last_step'] and hmac.compare_digest(totp(secret,s),code)),None)
            if matched is None:return False
            return db.execute('UPDATE workspace_mfa SET active=1,last_step=? WHERE username=? AND secret=? AND active=? AND last_step<?',(matched,username,row['secret'],int(not enroll),matched)).rowcount==1

