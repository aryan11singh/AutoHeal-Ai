"""Native FastAPI transport for AutoHeal's shared operation handlers.

The routes are registered directly with FastAPI, not proxied to Flask.
Authentication, request-size enforcement and response serialization are native
ASGI. Existing Flask deployment remains available for compatibility testing.
"""
import base64
import binascii
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import timedelta
import hmac
import inspect
import json
import logging
import math
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from app import BASE, register_operations
from security_controls import WindowLimiter, strict_json

MAX_BODY=65536
CSP="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
_context=ContextVar('autoheal_native_request')

def jsonify(*args,**kwargs):
    if args and kwargs:raise TypeError('Use one JSON representation.')
    if len(args)>1:return JSONResponse(list(args))
    return JSONResponse(args[0] if args else kwargs)

class RequestProxy:
    @property
    def args(self):return _context.get()[0].query_params
    @property
    def headers(self):return _context.get()[0].headers
    def get_json(self,silent=False):return _context.get()[1]

class RoleProxy:
    @property
    def role(self):return _context.get()[0].state.role

def file_response(directory,filename):
    root=Path(directory).resolve()
    path=(root/filename).resolve()
    if not path.is_relative_to(root) or not path.is_file():return JSONResponse({'error':'File not found.'},status_code=404)
    return FileResponse(path)

def normalize(result):
    if isinstance(result,tuple):
        body,status,*remaining=result
        response=body if isinstance(body,Response) else jsonify(body)
        response.status_code=status
        if remaining:response.headers.update(remaining[0])
        return response
    return result if isinstance(result,Response) else jsonify(result)

class NativeRouter:
    def __init__(self,app):
        self.app=app
        self.static_folder=str(BASE/'static')
        self.extensions={}
        self.logger=logging.getLogger('autoheal.api')
    def response_class(self,body,mimetype='text/plain'):return Response(body,media_type=mimetype)
    def get(self,path):return self.route(path,'GET')
    def post(self,path):return self.route(path,'POST')
    def route(self,path,method):
        def register(handler):
            params=re.findall(r'<(?:(int):)?([a-zA-Z_][a-zA-Z0-9_]*)>',path)
            native=re.sub(r'<int:([a-zA-Z_][a-zA-Z0-9_]*)>',r'{\1:int}',path)
            native=re.sub(r'<([a-zA-Z_][a-zA-Z0-9_]*)>',r'{\1}',native)
            async def endpoint(request:Request,**path_params):
                payload=None
                if method=='POST':
                    body=bytearray()
                    async for chunk in request.stream():
                        if len(body)+len(chunk)>MAX_BODY:return JSONResponse({'error':'Request exceeds 64 KiB.'},status_code=413)
                        body.extend(chunk)
                    content_type=request.headers.get('content-type','').split(';',1)[0].lower()
                    if body:
                        if request.headers.get('content-encoding','identity').lower()!='identity' or not (content_type=='application/json' or (content_type.startswith('application/') and content_type.endswith('+json'))):
                            return JSONResponse({'error':'Use uncompressed application/json.'},status_code=415)
                        try:payload=strict_json(body)
                        except (ValueError,UnicodeError,RecursionError):return JSONResponse({'error':'Invalid JSON object.'},status_code=400)
                token=_context.set((request,payload))
                try:return normalize(await run_in_threadpool(handler,**path_params))
                finally:_context.reset(token)
            endpoint.__name__=handler.__name__
            endpoint.__signature__=inspect.Signature([inspect.Parameter('request',inspect.Parameter.POSITIONAL_OR_KEYWORD,annotation=Request)]+[inspect.Parameter(name,inspect.Parameter.POSITIONAL_OR_KEYWORD,annotation=int if typ else str) for typ,name in params])
            extra={'requestBody':{'required':False,'content':{'application/json':{'schema':{'type':'object'}}}}} if method=='POST' else None
            self.app.add_api_route(native,endpoint,methods=[method],name=handler.__name__,openapi_extra=extra)
            return handler
        return register

def session_role(request):
    role=request.session.get('autoheal_role')
    expiry=request.session.get('autoheal_expiry',0)
    return role if role in ('operator','viewer') and type(expiry) in (int,float) and math.isfinite(expiry) and expiry>time.time() else None

def configure_native_oidc(app,config):
    from authlib.integrations.starlette_client import OAuth
    from oidc import role_from_claims
    issuer=config['issuer'].rstrip('/')
    redirect_uri=config['redirect_uri']
    for url in (issuer,redirect_uri):
        p=urlsplit(url)
        if p.scheme!='https' or not p.hostname or p.username or p.password or p.query or p.fragment:raise ValueError('OIDC issuer and callback must be HTTPS URLs without embedded credentials.')
    if urlsplit(redirect_uri).path!='/auth/callback':raise ValueError('OIDC callback must be /auth/callback.')
    if len(config['session_secret'])<32 or len(config['client_secret'])<24:raise ValueError('Configure private OIDC client and session secrets.')
    callback_origin=redirect_uri.removesuffix('/auth/callback')
    oauth=OAuth()
    oauth.register('keycloak',client_id=config['client_id'],client_secret=config['client_secret'],server_metadata_url=issuer+'/.well-known/openid-configuration',client_kwargs={'scope':'openid profile','code_challenge_method':'S256'})
    @app.get('/auth/login',include_in_schema=False)
    async def login(request:Request):
        request.session.clear()
        try:return await oauth.keycloak.authorize_redirect(request,redirect_uri)
        except Exception:return JSONResponse({'error':'Identity provider unavailable.'},status_code=503)
    @app.get('/auth/callback',include_in_schema=False)
    async def callback(request:Request):
        try:
            token=await oauth.keycloak.authorize_access_token(request)
            claims=token['userinfo']
            role=role_from_claims(claims)
            if claims.get('iss')!=issuer or not claims.get('sub') or type(claims.get('exp')) not in (int,float) or not math.isfinite(claims['exp']) or claims['exp']<=time.time():raise ValueError('Invalid identity claims')
            request.session.clear()
            if role is None:return JSONResponse({'error':'Account has no AutoHeal role.'},status_code=403)
            request.session.update(autoheal_role=role,autoheal_expiry=min(float(claims['exp']),time.time()+600))
            return RedirectResponse('/',status_code=302)
        except Exception:
            request.session.clear()
            return JSONResponse({'error':'Identity verification failed.'},status_code=401)
    @app.post('/auth/logout',include_in_schema=False)
    async def logout(request:Request):
        if request.headers.get('origin')!=callback_origin or not session_role(request):return JSONResponse({'error':'Same-origin authenticated logout required.'},status_code=403)
        request.session.clear()
        return JSONResponse({'status':'signed_out'})
    @app.get('/auth/signed-out',include_in_schema=False)
    async def signed_out():
        return Response('AutoHeal local session ended. <a href="/auth/login">Sign in again</a>',media_type='text/html')

class TrustedScheme:
    """Trust only forwarded HTTPS scheme in an explicitly isolated proxy deployment."""
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']=='http':
            values=[v for k,v in scope.get('headers',[]) if k==b'x-forwarded-proto']
            if values==[b'https']:scope={**scope,'scheme':'https'}
        await self.app(scope,receive,send)

def create_fastapi_app(db_path=BASE/'autoheal.db',operator_password=None,database_url=None,advisor=None,viewer_password=None,collector_password=None,oidc_config=None,trust_tls_proxy=False,local_web_auth=False,local_short_password=False,demo_short_viewer_password=False,workspace_registration=False):
    passwords={k:v for k,v in [('operator',operator_password),('viewer',viewer_password),('collector',collector_password)] if v is not None}
    if workspace_registration and (not local_web_auth or oidc_config or local_short_password):raise ValueError('Workspace registration requires standard native web authentication.')
    if demo_short_viewer_password and (not local_web_auth or oidc_config):raise ValueError('Demo viewer passwords require native web authentication.')
    if local_short_password and (not local_web_auth or oidc_config or trust_tls_proxy or database_url):raise ValueError('Short passwords are restricted to direct loopback SQLite web mode.')
    if any(not isinstance(p,str) or len(p)<(6 if local_short_password and role=='operator' else 12) for role,p in passwords.items()):raise ValueError('Passwords must meet the configured minimum length.')
    if passwords and 'operator' not in passwords:raise ValueError('Configure operator password first.')
    if len(set(passwords.values()))!=len(passwords):raise ValueError('Role passwords must be distinct.')
    if local_web_auth and (oidc_config or not operator_password):raise ValueError('Web authentication requires an operator password and cannot be combined with OIDC.')
    web=None
    if local_web_auth:
        from web_auth import WebAuth
        web=WebAuth(db_path,database_url,passwords,local_short_password=local_short_password,demo_short_viewer_password=demo_short_viewer_password,workspace_registration=workspace_registration)
    @asynccontextmanager
    async def lifespan(app):
        yield
        process=app.state.operations.extensions.get('process_lab')
        if process:await run_in_threadpool(process.close)
    app=FastAPI(title='AutoHeal AI API',version='15.0.0',docs_url=None,redoc_url=None,lifespan=lifespan)
    failed_auth=WindowLimiter(10,900)
    auth_flow=WindowLimiter(20,60)
    expensive=WindowLimiter(30,60)
    workspace_ingress=WindowLimiter(120,60)
    def limited(wait):return JSONResponse({'error':'Too many requests. Retry later.'},status_code=429,headers={'Retry-After':str(wait),'Cache-Control':'no-store'})
    @app.middleware('http')
    async def protect(request,call_next):
        path=request.url.path
        role='operator' if not passwords and not oidc_config else 'anonymous'
        error=None
        auth_paths={'/auth/login','/auth/callback','/auth/logout','/auth/signed-out'}
        # Direct ASGI peer only; never accept client-provided forwarding headers as identity.
        peer=request.client.host if request.client else 'unknown'
        if oidc_config and path in ('/auth/login','/auth/callback'):
            wait=auth_flow.hit(peer)
            if wait is not None:error=limited(wait)
        web_role=await run_in_threadpool(web.role,request) if web else None
        if web and path!='/healthz' and not web.secure_transport(request):error=JSONResponse({'error':'Web authentication requires permitted direct transport.'},status_code=403)
        workspace_api=path.startswith('/api/workspace/') or path in ('/workspace/','/workspace/agent')
        workspace_agent=workspace_registration and path in ('/api/workspace/telemetry','/api/workspace/recovery/claim','/api/workspace/recovery/result') and request.method=='POST'
        if error is None and path!='/healthz' and not (oidc_config and path in auth_paths) and not (web and path in web.paths):
            if workspace_agent:
                role='workspace_agent'
                wait=workspace_ingress.hit(peer)
                if wait is not None:error=limited(wait)
            elif passwords or oidc_config:
                username=None;password=''
                try:
                    scheme,data=request.headers.get('authorization','').split(' ',1)
                    if scheme.lower()=='basic':
                        username,password=base64.b64decode(data,validate=True).decode('utf-8').split(':',1)
                except (ValueError,UnicodeError,binascii.Error):username=None
                expected=passwords.get(username)
                has_auth='authorization' in request.headers
                wait=failed_auth.blocked(peer) if has_auth else None
                valid=bool(wait is None and expected and hmac.compare_digest(password.encode(),expected.encode()))
                if has_auth and not valid and wait is None:failed_auth.hit(peer)
                if wait is not None and not web_role and not (oidc_config and session_role(request)):error=limited(wait)
                elif oidc_config:
                    role=session_role(request) or ('collector' if valid and username=='collector' else 'anonymous')
                    if role=='anonymous':error=RedirectResponse('/auth/login',status_code=302) if path in ('/','/react/','/classic/') else JSONResponse({'error':'Keycloak sign-in required.'},status_code=401)
                    if error is None and request.method=='POST' and role in ('operator','viewer') and request.headers.get('origin')!=str(request.base_url).rstrip('/'):
                        error=JSONResponse({'error':'Same-origin session write required.'},status_code=403)
                elif web:
                    role=web_role or (username if valid else 'anonymous')
                    is_workspace=bool(web_role and web_role.startswith('workspace:'))
                    if is_workspace and path in ('/','/react/','/react','/classic/'):error=RedirectResponse('/workspace/',status_code=302)
                    elif is_workspace and not (workspace_api or path.startswith('/static/workspace.')):error=JSONResponse({'error':'Private workspace account cannot access the shared console.'},status_code=403)
                    elif workspace_api and not is_workspace:error=RedirectResponse('/login',status_code=302) if role=='anonymous' and path=='/workspace/' else JSONResponse({'error':'Workspace sign-in required.'},status_code=401 if role=='anonymous' else 403)
                    elif error is None and not web_role and path in ('/','/react/','/react','/classic/'):error=RedirectResponse('/login',status_code=302)
                    elif error is None and role=='anonymous':error=JSONResponse({'error':'Sign in required.'},status_code=401)
                    if error is None and is_workspace and ':member:' in web_role and request.method=='POST' and not (web_role.endswith(':operator') and path in ('/api/workspace/simulate','/api/workspace/logs')) and path!='/auth/logout':error=JSONResponse({'error':'Owner access required.'},status_code=403)
                    if error is None and web_role and request.method=='POST' and request.headers.get('origin')!=str(request.base_url).rstrip('/'):
                        error=JSONResponse({'error':'Same-origin session write required.'},status_code=403)
                elif valid:role=username
                else:error=JSONResponse({'error':'Valid AutoHeal credentials required.'},status_code=401,headers={'WWW-Authenticate':'Basic realm="AutoHeal", charset="UTF-8"'})
                if error is None and role=='viewer' and request.method not in ('GET','HEAD','OPTIONS'):error=JSONResponse({'error':'Viewer is read-only.'},status_code=403)
                if error is None and role=='collector' and (request.method!='POST' or path!='/api/logs/ingest'):error=JSONResponse({'error':'Collector access limited to log ingestion.'},status_code=403)
            origin=request.headers.get('origin')
            if error is None and request.method=='POST' and (request.headers.get('sec-fetch-site')=='cross-site' or (origin and origin!=str(request.base_url).rstrip('/'))):
                error=JSONResponse({'error':'Cross-origin write blocked.'},status_code=403)
        request.state.role=role
        if error is None and request.method=='POST':
            lengths=request.headers.getlist('content-length')
            if len(lengths)>1 or (lengths and not re.fullmatch(r'[0-9]{1,20}',lengths[0])):error=JSONResponse({'error':'Invalid content length.'},status_code=400)
            elif lengths and int(lengths[0])>MAX_BODY:error=JSONResponse({'error':'Request exceeds 64 KiB.'},status_code=413)
            if error is None and (path in ('/api/assistant','/api/code-repair/llm-start','/api/forecast') or path.startswith('/api/advanced-inference/')):
                wait=expensive.hit(peer)
                if wait is not None:error=limited(wait)
        response=error if error is not None else await call_next(request)
        response.headers.update({'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'same-origin' if web else 'no-referrer','Content-Security-Policy':CSP})
        response.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=(), payment=()'
        response.headers['X-Permitted-Cross-Domain-Policies']='none'
        if request.url.scheme=='https':response.headers['Strict-Transport-Security']='max-age=86400'
        if path.startswith('/api/') or path.startswith('/auth/') or operator_password or oidc_config:response.headers['Cache-Control']='no-store'
        return response
    if web:web.routes(app)
    if oidc_config:
        configure_native_oidc(app,oidc_config)
        app.add_middleware(SessionMiddleware,secret_key=oidc_config['session_secret'],session_cookie='autoheal_session',max_age=600,same_site='lax',https_only=True)
    if trust_tls_proxy:app.add_middleware(TrustedScheme)
    router=NativeRouter(app)
    app.state.operations=router
    register_operations(router,RequestProxy(),RoleProxy(),jsonify,file_response,db_path,operator_password,database_url,advisor,passwords,oidc_config,local_web_auth=local_web_auth)
    if workspace_registration:
        from workspace import register_workspace_routes
        register_workspace_routes(router,RequestProxy(),RoleProxy(),jsonify,file_response,db_path,database_url,advisor=advisor)
    app.mount('/static',StaticFiles(directory=BASE/'static'),name='static')
    return app
