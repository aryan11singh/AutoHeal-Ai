"""Browser acceptance of local form login, registration and logout."""
from pathlib import Path
import secrets
import socket
import tempfile
from threading import Thread
import time
import os
from playwright.sync_api import sync_playwright, expect
from uvicorn import Config, Server
from fastapi_app import create_fastapi_app

def run():
    with tempfile.TemporaryDirectory() as d:
        password=secrets.token_hex(3)
        app=create_fastapi_app(Path(d)/'web.db',operator_password=password,local_web_auth=True,local_short_password=True)
        sock=socket.socket()
        sock.bind(('127.0.0.1',0))
        base=f'http://127.0.0.1:{sock.getsockname()[1]}'
        server=Server(Config(app,log_level='warning'))
        thread=Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            else:raise RuntimeError('ASGI startup failed')
            with sync_playwright() as p:
                channel=os.environ.get('AUTOHEAL_BROWSER_CHANNEL')
                browser=p.chromium.launch(**({'channel':channel} if channel else {}))
                ctx=browser.new_context()
                page=ctx.new_page()
                page.goto(base+'/react/')
                expect(page.get_by_role('heading',name='Welcome back')).to_be_visible()
                page.get_by_role('link',name='Create an account').click()
                expect(page.get_by_role('heading',name='Create an account')).to_be_visible()
                page.get_by_label('Username').fill('browser-viewer')
                page.get_by_label('Password',exact=True).fill(password)
                page.get_by_label('Confirm password').fill(password)
                page.get_by_role('button',name='Create account').click()
                expect(page).to_have_url(base+'/login')
                def login(name):
                    page.get_by_label('Username').fill(name)
                    page.get_by_label('Password').fill(password)
                    page.get_by_role('button',name='Sign in').click()
                    expect(page.get_by_text('Role: '+('operator' if name=='operator' else 'viewer'),exact=False)).to_be_visible(timeout=15000)
                login('browser-viewer')
                expect(page.get_by_role('button',name='Simulate fault')).to_be_disabled()
                page.get_by_role('button',name='Sign out').click()
                expect(page).to_have_url(base+'/login')
                login('operator')
                expect(page.get_by_role('button',name='Simulate fault')).to_be_enabled()
                page.get_by_role('button',name='Sign out').click()
                expect(page).to_have_url(base+'/login')
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
                ctx.close()
                browser.close()
            print('Web authentication browser acceptance passed.')
        finally:
            server.should_exit=True
            thread.join(15)
            sock.close()

if __name__=='__main__':run()

