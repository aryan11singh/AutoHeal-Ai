"""Actual browser login using disposable, HTTPS Keycloak in CI."""
import os
import ssl
import tempfile
import time
from pathlib import Path
from threading import Thread
from urllib.request import urlopen
from urllib.error import URLError

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from app import create_app

ISSUER='https://127.0.0.1:9443/realms/autoheal'
BASE='https://127.0.0.1:8443'


def run():
    cert = os.environ['AUTOHEAL_TLS_CERT_FILE']
    key = os.environ['AUTOHEAL_TLS_KEY_FILE']
    trust=ssl.create_default_context(cafile=cert)
    for _ in range(120):
        try:
            with urlopen(ISSUER+'/.well-known/openid-configuration',context=trust,timeout=3) as r:
                if r.status==200:break
        except (URLError,OSError):pass
        time.sleep(1)
    else: raise RuntimeError('Keycloak discovery unavailable')
    # Authlib/requests validates the Keycloak certificate using this CA.
    os.environ['REQUESTS_CA_BUNDLE']=cert
    os.environ['SSL_CERT_FILE']=cert
    native=os.environ.get('AUTOHEAL_NATIVE_SSO')=='1'
    if native:
        from fastapi_app import create_fastapi_app as factory
    else: factory=create_app
    with tempfile.TemporaryDirectory() as directory:
        app=factory(Path(directory)/'sso.db',operator_password=os.environ['LEGACY_OPERATOR_PASSWORD'],
            oidc_config={'issuer':ISSUER,'client_id':'autoheal','client_secret':os.environ['AUTOHEAL_OIDC_CLIENT_SECRET'],
                'redirect_uri':BASE+'/auth/callback','session_secret':os.environ['AUTOHEAL_SESSION_SECRET']})
        if native:
            from uvicorn import Config,Server
            server=Server(Config(app,host='127.0.0.1',port=8443,ssl_certfile=cert,ssl_keyfile=key,log_level='warning'))
            thread=Thread(target=server.run,daemon=True);thread.start()
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            else:raise RuntimeError('Native HTTPS API did not start.')
        else:
            server=make_server('127.0.0.1',8443,app,threaded=True,ssl_context=(cert,key))
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch()
                def sign_in(username):
                    # Only the disposable browser test accepts its self-signed cert.
                    # Backchannel certificate trust is explicitly verified above.
                    ctx=browser.new_context(ignore_https_errors=True)
                    page=ctx.new_page()
                    page.goto(BASE,wait_until='domcontentloaded')
                    expect(page.locator('#username')).to_be_visible(timeout=20000)
                    page.locator('#username').fill(username)
                    page.locator('#password').fill(os.environ[username.upper()+'_SSO_PASSWORD'])
                    page.locator('#kc-login').click()
                    return ctx,page
                ctx,page=sign_in('operator')
                expect(page.locator('#runtime-status')).to_contain_text('Role: operator',timeout=20000)
                expect(page.locator('#sign-out')).to_be_visible()
                page.locator('#simulate').click()
                expect(page.locator('#incident-rows .status').first).to_have_text('open')
                expect(page.locator('main')).to_have_attribute('aria-busy','false')
                page.locator('#sign-out').click()
                expect(page.locator('body')).to_contain_text('local session ended')
                ctx.close()
                ctx,page=sign_in('viewer')
                expect(page.locator('#runtime-status')).to_contain_text('Role: viewer',timeout=20000)
                expect(page.locator('#simulate')).to_be_disabled()
                assert page.request.post(BASE+'/api/simulate',data={'scenario':'cpu'},headers={'Origin':BASE}).status==403
                ctx.close()
                ctx,page=sign_in('unassigned')
                expect(page.locator('body')).to_contain_text('Account has no AutoHeal role',timeout=20000)
                ctx.close()
                browser.close()
            # A basic human operator login cannot bypass Keycloak.
            from base64 import b64encode
            from urllib.request import Request
            from urllib.error import HTTPError
            req=Request(BASE+'/api/overview',headers={'Authorization':'Basic '+b64encode(('operator:'+os.environ['LEGACY_OPERATOR_PASSWORD']).encode()).decode()})
            try:
                urlopen(req,context=trust,timeout=5)
                raise AssertionError('Basic operator bypass unexpectedly allowed')
            except HTTPError as err:
                assert err.code==401
            print('Keycloak SSO acceptance passed: actual OIDC login, operator, viewer, unassigned role denial, local logout, Basic human bypass blocked.')
        finally:
            if native:server.should_exit=True;thread.join(timeout=10)
            else:app.extensions['process_lab'].close();server.shutdown();server.server_close();thread.join(timeout=5)

if __name__=='__main__':
    run()
