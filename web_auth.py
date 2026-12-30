"""Opt-in native web authentication; viewer and private workspace identities."""
import hashlib
import hmac
import re
import secrets
import time
from threading import Lock
from urllib.parse import parse_qs
from html import escape

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from storage import Store
from security_controls import WindowLimiter
from workspace_mfa import MFA
import workspace_team
import workspace_security

COOKIE = 'autoheal_web'
TTL = 1800
ITERATIONS = 600_000
RESERVED = {'operator', 'viewer', 'collector', 'admin', 'root'}
LOOPBACK = {'127.0.0.1', 'localhost', '::1'}


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), ITERATIONS).hex()


def render_page(signup=False, message='', status=200, minimum=12, workspace=False, workspace_enabled=False):
    title = 'Create operator workspace' if workspace else 'Create an account' if signup else 'Welcome back'
    action = '/workspace/signup' if workspace else '/signup' if signup else '/login'
    alternate = '<a href="/login">Sign in</a>' if signup else '<a href="/signup">Create an account</a>'
    maximum = 256
    workspace_field = '<label for="workspace">Workspace name</label><input id="workspace" name="workspace" maxlength="80" required>' if workspace else ''
    workspace_link = '<p class="foot"><a href="/workspace/signup">Create operator workspace</a></p><p class="foot"><a href="/workspace/recover-account">Recover workspace account</a></p>' if workspace_enabled and not workspace else ''
    confirm = f'<label for="confirm">Confirm password</label><input id="confirm" name="confirm" type="password" autocomplete="new-password" minlength="{minimum}" maxlength="{maximum}" required>' if signup else ''
    note = 'New accounts have read-only viewer access.' if signup else 'Use your operator credentials or registered viewer account.'
    if not signup and workspace_enabled:note='Sign in with your operator workspace, administrator or viewer account.'
    if workspace:note = 'Your private workspace, servers and telemetry. Choose a password of at least 12 characters.'
    if signup and minimum==6:note += ' Choose at least 6 characters; a longer password is recommended.'
    otp_field = '<label for="otp">Authenticator code (if enabled)</label><input id="otp" name="otp" inputmode="numeric" autocomplete="one-time-code" maxlength="6">' if workspace_enabled and not signup else ''
    password_min = f'minlength="{minimum}"' if signup else ''
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} | AutoHeal AI</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#0a101b;color:#edf3ff;font:16px system-ui,sans-serif;min-height:100vh;display:grid;place-items:center;padding:24px}}main{{max-width:440px;width:100%;background:#131d2d;border:1px solid #26364e;border-radius:18px;padding:36px;box-shadow:0 24px 70px #0005}}.brand{{display:flex;align-items:center;gap:12px;font-weight:700;font-size:20px}}.mark{{display:grid;place-items:center;width:40px;height:40px;border-radius:12px;background:#5bc5ec;color:#071424;font-size:22px}}h1{{font-size:28px;margin:32px 0 8px}}p{{color:#a9bad0;line-height:1.6}}form{{display:grid;gap:10px;margin:24px 0}}label{{font-size:14px;font-weight:600}}input{{background:#0a1322;border:1px solid #3b4d66;color:#edf3ff;border-radius:8px;padding:13px;font:inherit;margin-bottom:8px;width:100%}}button{{background:#5bc5ec;color:#071424;border:0;border-radius:8px;font:inherit;font-weight:700;padding:13px;cursor:pointer}}a{{color:#79d1f4}}button:focus-visible,input:focus-visible,a:focus-visible{{outline:3px solid #e0baff;outline-offset:3px}}.message{{color:#ffc4be;background:#39242c;padding:12px;border-radius:8px}}.foot{{font-size:14px;text-align:center}} 
    </style></head><body><main><div class="brand"><span class="mark" aria-hidden="true">A</span>AutoHeal AI</div><h1>{title}</h1><p>{note}</p>{f'<p class="message" role="alert">{escape(message)}</p>' if message else ''}<form method="post" action="{action}">{workspace_field}<label for="username">Username</label><input id="username" name="username" autocomplete="username" maxlength="64" required><label for="password">Password</label><input id="password" name="password" type="password" autocomplete="{'new-password' if signup else 'current-password'}" {password_min} maxlength="{maximum}" required>{confirm}{otp_field}<button type="submit">{'Create workspace' if workspace else 'Create account' if signup else 'Sign in'}</button></form><p class="foot">{alternate}</p>{workspace_link}</main></body></html>"""
    return HTMLResponse(html, status_code=status)


class WebAuth:
    paths = {'/login', '/signup', '/auth/logout'}
    def __init__(self, path, database_url, passwords, local_short_password=False, demo_short_viewer_password=False, workspace_registration=False):
        self.store = Store(path, database_url)
        self.passwords = passwords
        self.workspace_registration = workspace_registration
        self.paths = set(self.paths) | ({'/workspace/signup','/workspace/join','/workspace/recover-account'} if workspace_registration else set())
        self.local_short_password = local_short_password
        self.minimum = 6 if local_short_password or demo_short_viewer_password else 12
        with self.store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS web_users (username TEXT PRIMARY KEY, salt TEXT NOT NULL, password_hash TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS workspace_accounts (username TEXT PRIMARY KEY, workspace_id TEXT UNIQUE NOT NULL, workspace_name TEXT NOT NULL)')
        self.mfa = MFA(self.store) if workspace_registration else None
        workspace_team.initialize(self.store)
        if workspace_registration:workspace_security.initialize(self.store)
        self.recovery_attempts=WindowLimiter(5,900)
        self.sessions = {}
        self.lock = Lock()
        self.attempts = WindowLimiter(10, 60)
        self.registrations = WindowLimiter(5, 600)
        self.dummy_salt = secrets.token_hex(16)

    def secure_transport(self, request):
        loopback = request.url.hostname in LOOPBACK and request.client and request.client.host in LOOPBACK
        if self.local_short_password:
            return bool(loopback and not any(k == 'forwarded' or k.startswith('x-forwarded-') for k in request.headers))
        return request.url.scheme == 'https' or loopback

    def register(self, name, password, workspace=None):
        salt = secrets.token_hex(16)
        digest = hash_password(password, salt)
        with self.store.connect() as db:
            added = db.execute('INSERT INTO web_users(username,salt,password_hash) VALUES(?,?,?) ON CONFLICT(username) DO NOTHING', (name, salt, digest)).rowcount == 1
            if added and workspace is not None:
                db.execute('INSERT INTO workspace_accounts(username,workspace_id,workspace_name) VALUES(?,?,?)',(name,secrets.token_hex(16),workspace))
            return added

    def authenticate(self, name, password, otp='', session=False):
        def result(role,marker=None):return (role,marker) if session and role else role
        if len(password) < self.minimum:return None
        if name in ('operator', 'viewer') and name in self.passwords:
            return result(name) if hmac.compare_digest(password.encode(), self.passwords[name].encode()) else None
        with self.store.connect() as db:
            row = db.execute('SELECT u.salt,u.password_hash,w.workspace_id FROM web_users AS u LEFT JOIN workspace_accounts AS w ON w.username=u.username WHERE u.username=?', (name,)).fetchone()
        digest = hash_password(password, row['salt'] if row else self.dummy_salt)
        if not row or not hmac.compare_digest(digest, row['password_hash']):return None
        if row['workspace_id']:
            if not self.workspace_registration or len(password)<12:return None
            if self.mfa.active(name):
                return result('workspace:'+row['workspace_id']+':mfa',row['password_hash']) if self.mfa.verify(name,otp,expected_hash=row['password_hash']) else None
            return result('workspace:'+row['workspace_id'],row['password_hash'])
        with self.store.connect() as db:
            member=db.execute('SELECT workspace_id,role,revoked FROM workspace_members WHERE username=?',(name,)).fetchone()
        if member:
            if not self.workspace_registration or member['revoked'] or len(password)<12:return None
            verified=self.mfa.active(name)
            if verified and not self.mfa.verify(name,otp,expected_hash=row['password_hash']):return None
            return result('workspace:'+member['workspace_id']+':member:'+name+(':mfa' if verified else '')+':'+member['role'],row['password_hash'])
        return result('viewer')

    def role(self, request):
        token=request.cookies.get(COOKIE,'')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}',token):return None
        with self.lock:
            record=self.sessions.get(token)
            if not record or record[1]<=time.monotonic():
                self.sessions.pop(token,None);return None
        role=record[0];valid=True
        if role.startswith('workspace:') and self.mfa:
            wid=role.split(':')[1]
            with self.store.connect() as db:
                user=workspace_security.principal(db,role)
                valid=bool(user and record[2] and hmac.compare_digest(record[2],user['password_hash']))
                if valid and ':member:' in role:
                    member=db.execute('SELECT role FROM workspace_members WHERE username=? AND workspace_id=? AND revoked=0',(user['username'],wid)).fetchone()
                    valid=bool(member and member['role']==role.split(':')[-1])
            if valid:
                active=self.mfa.active(user['username'])
                valid=active==workspace_security.mfa_session(role)
        with self.lock:
            if valid and self.sessions.get(token)==record and record[1]>time.monotonic():return role
            self.sessions.pop(token,None)
        return None

    def revoke(self, request):
        with self.lock:
            self.sessions.pop(request.cookies.get(COOKIE, ''), None)

    def issue(self, role, marker=None):
        with self.lock:
            now = time.monotonic()
            self.sessions = {key: value for key, value in self.sessions.items() if value[1] > now}
            if len(self.sessions) >= 4096:
                return None
            token = secrets.token_urlsafe(32)
            self.sessions[token] = (role, now + TTL, marker)
            return token

    def routes(self, app):
        def page(signup=False,message='',status=200,workspace=False):
            return render_page(signup,message,status,12 if workspace else self.minimum,workspace,self.workspace_registration)
        def join_page(message='',status=200):
            html=render_page(True,message,status,12,True,False).body.decode()
            html=html.replace('Create operator workspace','Join workspace').replace('/workspace/signup','/workspace/join').replace('Workspace name','Invitation token').replace('name="workspace"','name="invite"').replace('Create workspace','Join workspace')
            return HTMLResponse(html,status_code=status)
        @app.get('/login', include_in_schema=False)
        async def login_page(request: Request):
            role=await run_in_threadpool(self.role,request)
            return RedirectResponse('/workspace/' if role.startswith('workspace:') else '/react/', status_code=303) if role else page()

        @app.get('/signup', include_in_schema=False)
        async def signup_page():
            return page(True)

        async def submit(request, signup, workspace=False, joining=False):
            def form(message='',status=200):return join_page(message,status) if joining else page(signup,message,status,workspace)
            if request.headers.get('origin') != str(request.base_url).rstrip('/') or request.headers.get('sec-fetch-site') == 'cross-site':
                return form('Same-origin form required.', 403)
            peer = request.client.host if request.client else 'unknown'
            wait = (self.registrations if signup else self.attempts).hit(peer)
            if wait is not None:
                return JSONResponse({'error':'Too many attempts. Try again later.'}, status_code=429, headers={'Retry-After':str(wait)})
            if request.headers.get('content-type','').split(';',1)[0] != 'application/x-www-form-urlencoded':
                return form('Invalid form.', 415)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 8192:
                    return form('Form too large.', 413)
            try:
                values = parse_qs(body.decode('utf-8'), strict_parsing=True, keep_blank_values=True, max_num_fields=4, errors='strict')
                expected=({'username','password','confirm','workspace'} if workspace else {'username','password','confirm'} if signup else {'username','password'})
                if joining:expected={'username','password','confirm','invite'}
                if not signup and self.workspace_registration and 'otp' in values:expected.add('otp')
                if set(values) != expected or any(len(v)!=1 for v in values.values()):
                    raise ValueError()
                name = values['username'][0].strip().lower()
                password = values['password'][0]
                if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,63}', name) or not 1 <= len(password) <= 256:
                    raise ValueError()
                workspace_name=values['workspace'][0].strip() if workspace else None
                if workspace and (not workspace_name or len(workspace_name)>80 or any(ord(c)<32 for c in workspace_name)):raise ValueError()
                if signup and (name in RESERVED or len(password)<(12 if workspace or joining else self.minimum) or password!=values['confirm'][0]):
                    raise ValueError()
            except (ValueError, UnicodeError):
                return form('Check username, workspace name, password and confirmation. Use at least '+str(12 if workspace or joining else self.minimum)+' characters when registering.',400)
            if signup:
                if joining:
                    salt=secrets.token_hex(16)
                    hashed=await run_in_threadpool(hash_password,password,salt)
                    if not await run_in_threadpool(workspace_team.join,self.store,name,salt,hashed,values['invite'][0]):return form('Invalid invite or unavailable username.',400)
                    return RedirectResponse('/login',status_code=303)
                if not await run_in_threadpool(self.register, name, password, workspace_name):
                    return form('Account could not be created. Choose another username.',400)
                return RedirectResponse('/login', status_code=303)
            authenticated = await run_in_threadpool(self.authenticate, name, password, values.get('otp',[''])[0],True)
            if not authenticated:
                return page(False, 'Invalid username or password.', 401)
            role,marker=authenticated
            self.revoke(request)
            token = self.issue(role,marker)
            if token is None:
                return page(False, 'Session capacity reached. Try again later.', 503)
            response = RedirectResponse('/workspace/' if role.startswith('workspace:') else '/react/', status_code=303)
            response.set_cookie(COOKIE, token, max_age=TTL, httponly=True, secure=request.url.scheme=='https', samesite='strict')
            return response

        @app.post('/login', include_in_schema=False)
        async def login(request: Request):
            return await submit(request, False)

        @app.post('/signup', include_in_schema=False)
        async def signup(request: Request):
            return await submit(request, True)

        if self.workspace_registration:
            def recovery_page(message='',status=200):
                return HTMLResponse("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Workspace account recovery</title><body style="font:16px system-ui;max-width:420px;margin:4em auto;padding:16px;background:#131d2d;color:#edf3ff"><h1>Recover workspace account</h1><p>Use a previously saved recovery code. A successful reset invalidates all codes, old sessions and MFA enrollment. Set up MFA again after signing in.</p>"""+('<p role="status">'+escape(message)+'</p>' if message else '')+"""<form method="post" action="/workspace/recover-account" style="display:grid;gap:12px"><label>Username<input name="username" required maxlength="64" autocomplete="username"></label><label>Recovery code<input name="code" required maxlength="32" autocomplete="off"></label><label>New password<input name="password" type="password" minlength="12" maxlength="256" required autocomplete="new-password"></label><label>Confirm password<input name="confirm" type="password" minlength="12" maxlength="256" required autocomplete="new-password"></label><button>Reset account</button></form><p><a style="color:#79d1f4" href="/login">Sign in</a></p></body></html>""",status_code=status)
            @app.get('/workspace/recover-account',include_in_schema=False)
            async def recovery_get():return recovery_page()
            @app.post('/workspace/recover-account',include_in_schema=False)
            async def recovery_post(request:Request):
                if request.headers.get('origin')!=str(request.base_url).rstrip('/') or request.headers.get('sec-fetch-site')=='cross-site':return recovery_page('Same-origin form required.',403)
                peer=request.client.host if request.client else 'unknown'
                if self.recovery_attempts.hit(peer) is not None:return recovery_page('Too many attempts.',429)
                if request.headers.get('content-type','').split(';',1)[0]!='application/x-www-form-urlencoded':return recovery_page('Invalid form.',415)
                body=bytearray()
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body)>4096:return recovery_page('Form too large.',413)
                try:
                    values=parse_qs(body.decode('utf-8'),strict_parsing=True,keep_blank_values=True,max_num_fields=4,errors='strict')
                    if set(values)!={'username','code','password','confirm'} or any(len(v)!=1 for v in values.values()):raise ValueError()
                    name=values['username'][0].strip().lower();code=values['code'][0];password=values['password'][0]
                    if password!=values['confirm'][0]:raise ValueError()
                except (ValueError,UnicodeError):return recovery_page('Invalid recovery details.',400)
                if not await run_in_threadpool(workspace_security.reset_account,self.store,name,code,password,hash_password):return recovery_page('Invalid recovery details.',400)
                self.revoke(request)
                response=recovery_page('Account reset. Sign in with the new password and enroll MFA again.')
                response.delete_cookie(COOKIE,httponly=True,secure=request.url.scheme=='https',samesite='strict')
                return response
            @app.get('/workspace/join',include_in_schema=False)
            async def join_get():return join_page()
            @app.post('/workspace/join',include_in_schema=False)
            async def join_post(request:Request):return await submit(request,True,joining=True)
            @app.get('/workspace/signup', include_in_schema=False)
            async def workspace_signup_page():return page(True,workspace=True)
            @app.post('/workspace/signup', include_in_schema=False)
            async def workspace_signup(request: Request):return await submit(request,True,True)

        @app.post('/auth/logout', include_in_schema=False)
        async def logout(request: Request):
            if request.headers.get('origin') != str(request.base_url).rstrip('/') or not await run_in_threadpool(self.role,request):
                return JSONResponse({'error':'Same-origin authenticated logout required.'}, status_code=403)
            self.revoke(request)
            response = JSONResponse({'status':'signed_out'})
            response.delete_cookie(COOKIE, httponly=True, secure=request.url.scheme=='https', samesite='strict')
            return response
