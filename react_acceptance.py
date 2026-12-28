"""Local Chromium acceptance of React + native FastAPI, no external services."""
from pathlib import Path
import os
import socket
import tempfile
from threading import Thread
import time
import secrets
from playwright.sync_api import sync_playwright, expect
from uvicorn import Config, Server
from fastapi_app import create_fastapi_app

def run():
    with tempfile.TemporaryDirectory() as d:
        password=secrets.token_hex(24);viewer=secrets.token_hex(24)
        def advisor(_):return 'Read-only test advice.'
        app=create_fastapi_app(Path(d)/'react.db',operator_password=password,viewer_password=viewer,advisor=advisor)
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=Server(Config(app,host='127.0.0.1',port=port,log_level='warning'))
        thread=Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            else:raise RuntimeError('ASGI startup failed')
            with sync_playwright() as p:
                channel=os.environ.get('AUTOHEAL_BROWSER_CHANNEL')
                browser=p.chromium.launch(**({'channel':channel} if channel else {}))
                def page_for(role,pw):
                    ctx=browser.new_context(http_credentials={'username':role,'password':pw})
                    page=ctx.new_page()
                    page.goto(f'http://127.0.0.1:{port}/react/')
                    expect(page.get_by_text('Role: '+role,exact=False)).to_be_visible(timeout=15000)
                    return ctx,page
                ctx,page=page_for('operator',password)
                page.get_by_role('button',name='Simulate fault').click()
                expect(page.get_by_role('row').filter(has_text='Request latency spike')).to_contain_text('open')
                page.get_by_role('button',name='Approve',exact=True).first.click()
                expect(page.get_by_role('row').filter(has_text='Request latency spike')).to_contain_text('approved')
                page.get_by_role('button',name='Test rollback',exact=True).click()
                page.get_by_role('button',name='Recover',exact=True).first.click()
                expect(page.get_by_role('row').filter(has_text='Request latency spike')).to_contain_text('resolved')
                page.get_by_role('button',name='Ask local AI').click()
                expect(page.get_by_text('Read-only test advice.')).to_be_visible()
                page.get_by_role('button',name='Load example').click()
                expect(page.locator('#features')).not_to_have_value('')
                page.get_by_role('button',name='Estimate risk').click()
                expect(page.get_by_text('risk_score',exact=False)).to_be_visible()
                page.get_by_role('button',name='Analyze',exact=True).click()
                expect(page.get_by_text('dependency',exact=False).first).to_be_visible()
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
                ctx.close()
                ctx,page=page_for('viewer',viewer)
                expect(page.get_by_role('button',name='Simulate fault')).to_be_disabled()
                expect(page.get_by_role('button',name='Ask local AI')).to_be_disabled()
                ctx.close();browser.close()
            print('React and native FastAPI browser workflow verified.')
        finally:
            server.should_exit=True;thread.join(15);sock.close()

if __name__=='__main__':run()
