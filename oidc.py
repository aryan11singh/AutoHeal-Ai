"""Optional Keycloak OIDC browser session. No access/refresh tokens in the session."""
from datetime import timedelta
import time
from urllib.parse import urlsplit
from flask import jsonify, redirect, request, session


def role_from_claims(claims):
    roles = claims.get('autoheal_roles', [])
    if not isinstance(roles, list):
        return None
    if 'autoheal-operator' in roles:
        return 'operator'
    if 'autoheal-viewer' in roles:
        return 'viewer'
    return None


def session_role():
    role = session.get('autoheal_role')
    expiry = session.get('autoheal_expiry', 0)
    return role if role in ('operator','viewer') and isinstance(expiry,(int,float)) and expiry > time.time() else None


def configure_oidc(app, config):
    from authlib.integrations.flask_client import OAuth
    issuer = config['issuer'].rstrip('/')
    redirect_uri = config['redirect_uri']
    for url in (issuer, redirect_uri):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('OIDC issuer and callback must be HTTPS URLs without embedded credentials.')
    if urlsplit(redirect_uri).path != '/auth/callback':
        raise ValueError('OIDC callback must be /auth/callback.')
    if len(config['session_secret']) < 32 or len(config['client_secret']) < 24:
        raise ValueError('Configure private OIDC client and session secrets.')
    callback_origin = redirect_uri.removesuffix('/auth/callback')
    app.secret_key = config['session_secret']
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',PERMANENT_SESSION_LIFETIME=timedelta(minutes=10),
        SESSION_REFRESH_EACH_REQUEST=False,SESSION_COOKIE_NAME='autoheal_session')
    oauth = OAuth(app)
    oauth.register('keycloak',client_id=config['client_id'],client_secret=config['client_secret'],
        server_metadata_url=issuer+'/.well-known/openid-configuration',
        client_kwargs={'scope':'openid profile','code_challenge_method':'S256'})

    @app.get('/auth/login')
    def oidc_login():
        session.clear()
        try:
            return oauth.keycloak.authorize_redirect(redirect_uri)
        except Exception:
            app.logger.warning('OIDC authorization initialization failed.')
            return jsonify(error='Identity provider unavailable.'),503

    @app.get('/auth/callback')
    def oidc_callback():
        try:
            token = oauth.keycloak.authorize_access_token()
            claims = token['userinfo']  # Authlib verifies ID token signature/state/nonce/audience.
            role = role_from_claims(claims)
            if claims.get('iss') != issuer or not claims.get('sub') or not isinstance(claims.get('exp'),(int,float)) or claims['exp'] <= time.time():
                raise ValueError('Invalid identity claims')
            session.clear()
            if role is None:
                return jsonify(error='Account has no AutoHeal role.'),403
            session['autoheal_role'] = role
            session['autoheal_expiry'] = min(float(claims['exp']),time.time()+600)
            session.permanent = True
            return redirect('/')
        except Exception:
            session.clear()
            app.logger.warning('OIDC callback rejected.')
            return jsonify(error='Identity verification failed.'),401

    @app.post('/auth/logout')
    def oidc_logout():
        if request.headers.get('Origin') != callback_origin or not session_role():
            return jsonify(error='Same-origin authenticated logout required.'),403
        session.clear()
        return jsonify(status='signed_out')

    @app.get('/auth/signed-out')
    def oidc_signed_out():
        return 'AutoHeal local session ended. <a href="/auth/login">Sign in again</a>'
