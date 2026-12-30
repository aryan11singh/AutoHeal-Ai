"""Real Chromium acceptance for private operator registration and dashboard."""
from pathlib import Path
import os
import secrets
import socket
import tempfile
from threading import Thread
import time
from playwright.sync_api import sync_playwright, expect
from uvicorn import Config, Server
from fastapi_app import create_fastapi_app

def run():
    with tempfile.TemporaryDirectory() as d:
        app=create_fastapi_app(Path(d)/'db',operator_password='legacy-operator-example',local_web_auth=True,workspace_registration=True)
        sock=socket.socket();sock.bind(('127.0.0.1',0))
        base='http://127.0.0.1:'+str(sock.getsockname()[1])
        server=Server(Config(app,log_level='warning'))
        thread=Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            else:raise RuntimeError('ASGI startup failed')
            with sync_playwright() as p:
                channel=os.environ.get('AUTOHEAL_BROWSER_CHANNEL')
                browser=p.chromium.launch(**({'channel':channel} if channel else {}))
                page=browser.new_page()
                page.goto(base+'/login')
                page.get_by_role('link',name='Create operator workspace').click()
                page.get_by_label('Workspace name').fill('Private QA workspace')
                page.get_by_label('Username').fill('workspace-qa')
                password=secrets.token_urlsafe(18)
                page.get_by_label('Password',exact=True).fill(password)
                page.get_by_label('Confirm password').fill(password)
                page.get_by_role('button',name='Create workspace').click()
                expect(page).to_have_url(base+'/login')
                page.get_by_label('Username').fill('workspace-qa')
                page.get_by_label('Password').fill(password)
                page.get_by_role('button',name='Sign in').click()
                expect(page.get_by_role('heading',name='Private QA workspace')).to_be_visible()
                page.get_by_label('Server name').fill('checkout')
                page.get_by_role('button',name='Register server').click()
                expect(page.get_by_label('Server API key')).to_be_visible()
                expect(page.locator('#server-rows').get_by_role('cell',name='checkout')).to_be_visible()
                page.get_by_role('button',name='Simulate fault').click()
                expect(page.get_by_role('heading',name='Incident intelligence')).to_be_visible()
                page.get_by_role('button',name='Investigate',exact=True).click()
                expect(page.locator('#investigation-result')).to_contain_text('No verified resolution')
                expect(page.get_by_role('button',name='Approve')).to_be_visible()
                page.get_by_role('button',name='Approve').click()
                expect(page.get_by_role('button',name='Recover',exact=True)).to_be_visible()
                page.get_by_role('button',name='Recover',exact=True).click()
                expect(page.get_by_role('cell',name='resolved',exact=True)).to_be_visible()
                page.get_by_role('button',name='Analyze & save summary').click()
                expect(page.get_by_text('Private aggregate saved.')).to_be_visible()
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
                page.get_by_role('button',name='Sign out').click()
                expect(page).to_have_url(base+'/login')
                browser.close()
                print('Private workspace browser acceptance passed.')
        finally:
            server.should_exit=True
            thread.join(15)
            sock.close()
if __name__=='__main__':run()
