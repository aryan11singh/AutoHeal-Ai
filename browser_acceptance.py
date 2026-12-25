"""End-to-end Chromium acceptance of the local AutoHeal dashboard."""
import re
import secrets
import tempfile
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from app import create_app


def run():
    with tempfile.TemporaryDirectory() as directory:
        operator, viewer = secrets.token_hex(24), secrets.token_hex(24)
        app = create_app(Path(directory) / 'browser.db', operator_password=operator, viewer_password=viewer)
        server = make_server('127.0.0.1', 0, app, threaded=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                errors = []
                def new_page(role, password, width=1440, height=900):
                    context = browser.new_context(http_credentials={'username': role, 'password': password}, viewport={'width': width, 'height': height})
                    page = context.new_page()
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(base, wait_until='domcontentloaded')
                    expect(page.locator('#runtime-status')).to_contain_text(f'Role: {role}', timeout=15000)
                    return context, page

                operator_context, page = new_page('operator', operator)
                expect(page.get_by_role('heading', name='Operations overview')).to_be_visible()
                expect(page.locator('#cpu')).to_have_text(re.compile(r'^\d+%$'))
                page.locator('#scenario').select_option('latency')
                page.locator('#simulate').click()
                row = page.locator('#incident-rows tr').first
                expect(row.locator('.status')).to_have_text('open')
                row.get_by_role('button', name='Plan').click()
                expect(page.locator('#notice')).to_contain_text('Plan:')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                row.get_by_role('button', name='Approve').click()
                expect(row.locator('.status')).to_have_text('approved')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                row.get_by_role('button', name='Test rollback').click()
                expect(page.locator('#notice')).to_contain_text('old sandbox state restored')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                expect(row.locator('.status')).to_have_text('approved')
                row.get_by_role('button', name='Recover').click()
                expect(row.locator('.status')).to_have_text('resolved')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                expect(page.locator('#audit-list')).to_contain_text('ROLLED_BACK')
                page.locator('[data-repair="start"]').click()
                expect(page.locator('#repair-status')).to_contain_text('proposed')
                expect(page.locator('#repair-diff')).to_contain_text('candidate.py')
                expect(page.locator('main')).to_have_attribute('aria-busy','false')
                expect(page.locator('[data-repair="apply"]')).to_be_disabled()
                page.locator('[data-repair="approve"]').click()
                expect(page.locator('#repair-status')).to_contain_text('approved')
                expect(page.locator('main')).to_have_attribute('aria-busy','false')
                page.locator('[data-repair="rollback-test"]').click()
                expect(page.locator('#repair-status')).to_contain_text('failed; original retained')
                expect(page.locator('main')).to_have_attribute('aria-busy','false')
                page.locator('[data-repair="apply"]').click()
                expect(page.locator('#repair-status')).to_contain_text('recovered')
                expect(page.locator('main')).to_have_attribute('aria-busy','false')
                page.locator('#rising').click()
                page.locator('#forecast-form button[type=submit]').click()
                expect(page.locator('#forecast-result')).to_contain_text('risk')
                expect(page.locator('#forecast-result .risk')).to_be_visible()
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                page.locator('#log-example').click()
                page.locator('#logs-form button[type=submit]').click()
                expect(page.locator('#log-result')).to_contain_text('4 logs analyzed')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')
                page.locator('#ingest-logs').click()
                expect(page.locator('#notice')).to_contain_text('Saved batch')
                expect(page.locator('main')).to_have_attribute('aria-busy', 'false')

                def action(name, state):
                    page.locator(f'[data-process="{name}"]').click()
                    expect(page.locator('#process-state article').first.locator('strong')).to_have_text(state)
                    expect(page.locator('main')).to_have_attribute('aria-busy', 'false')

                action('start', 'healthy')
                old_pid = page.locator('#process-state article').nth(1).locator('strong').inner_text()
                action('crash', 'failed')
                expect(page.locator('[data-process="recover"]')).to_be_disabled()
                action('approve', 'approved')
                action('recover', 'healthy')
                new_pid = page.locator('#process-state article').nth(1).locator('strong').inner_text()
                assert old_pid != new_pid and new_pid.isdigit(), 'Restart must create a new worker'
                expect(page.locator('#process-detail')).to_contain_text('Health probe: passed')
                action('stop', 'stopped')
                page.reload()
                expect(page.locator('#resolved')).to_have_text('1')
                operator_context.close()

                viewer_context, mobile = new_page('viewer', viewer, width=390, height=844)
                expect(mobile.locator('#simulate')).to_be_disabled()
                expect(mobile.locator('#incident-rows tr').first).to_contain_text('Read only')
                expect(mobile.locator('[data-process="start"]')).to_be_disabled()
                expect(mobile.locator('[data-repair="start"]')).to_be_disabled()
                for panel in mobile.locator('main .panel').all():
                    box = panel.bounding_box()
                    assert box and box['x'] >= 0 and box['x'] + box['width'] <= 391, 'Mobile panel exceeds viewport'
                viewer_context.close()
                browser.close()
                assert not errors, f'Browser runtime errors: {errors}'
                print('Chromium acceptance passed: operator workflow, rollback, forecast, logs, real owned-process restart, persistence, viewer restrictions, mobile width.')
        finally:
            app.extensions['process_lab'].close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == '__main__':
    run()
