"""Destructive reliability drill ONLY for disposable GitHub-hosted CI Compose stack."""
import hashlib
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from deployment_check import expected, request, wait_for

BASE = 'http://127.0.0.1:5050'
COMPOSE = ('docker', 'compose', '-f', 'compose.yaml', '-f', 'compose.asgi.yaml',
           '-f', 'compose.monitoring.yaml')
TABLES = ('incidents', 'audit', 'samples', 'lab_states', 'log_batches',
          'ingestion_keys', 'process_events')


def guard():
    if (os.getenv('GITHUB_ACTIONS') != 'true' or os.getenv('RUNNER_ENVIRONMENT') != 'github-hosted'
            or os.getenv('COMPOSE_PROJECT_NAME') != 'autoheal-ci-' + os.getenv('GITHUB_RUN_ID', '')):
        raise RuntimeError('This drill is restricted to its disposable GitHub-hosted CI project.')


def compose(*args, **kwargs):
    return subprocess.run([*COMPOSE, *args], check=True, timeout=120, **kwargs)


def pg(*args, **kwargs):
    return compose('exec', '-T', 'postgres', *args, **kwargs)


def fingerprint(db):
    result = {}
    for table in TABLES:
        # A canonical, sorted representation of every row; never print database contents.
        sql = f'SELECT row_to_json(t)::text FROM public.{table} t ORDER BY row_to_json(t)::text COLLATE "C"'
        raw = pg('psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1', '-U', 'autoheal',
                 '-d', db, '-c', sql, stdout=subprocess.PIPE).stdout
        result[table] = {'rows': len(raw.splitlines()), 'sha256': hashlib.sha256(raw).hexdigest()}
    return result


def soak(credentials, count=600, concurrency=4):
    def one(i):
        started = time.monotonic()
        path = '/api/overview' if i % 2 else '/api/model/health'
        payload = json.loads(expected(request(BASE, path, credentials=credentials), 200))
        if not isinstance(payload, dict):
            raise RuntimeError('Unexpected response shape')
        return (time.monotonic() - started) * 1000
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        latencies = sorted(pool.map(one, range(count)))
    elapsed = time.monotonic() - start
    return {'requests': count, 'errors': 0, 'concurrency': concurrency,
            'p95_ms': round(latencies[(95 * count + 99) // 100 - 1], 2),
            'elapsed_s': round(elapsed, 2)}


def run():
    guard()
    credentials = ('operator', os.environ['AUTOHEAL_PASSWORD'])
    # The existing deployment acceptance has stopped its owned demo process.
    expected(request(BASE, '/healthz?ready=1'), 200)
    if json.loads(expected(request(BASE, '/api/process-lab', credentials=credentials), 200))['state'] != 'stopped':
        raise RuntimeError('Refusing to interrupt active repair lab')
    before = fingerprint('autoheal')
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='autoheal-restore-') as root:
        dump = Path(root) / 'backup.dump'
        with dump.open('wb') as out:
            pg('pg_dump', '-U', 'autoheal', '-d', 'autoheal', '-Fc', stdout=out)
        if not dump.stat().st_size:
            raise RuntimeError('Empty backup')
        pg('createdb', '-U', 'autoheal', 'autoheal_reliability_restore')
        try:
            with dump.open('rb') as source:
                pg('pg_restore', '-U', 'autoheal', '-d', 'autoheal_reliability_restore',
                   '--exit-on-error', '--single-transaction', stdin=source)
            if fingerprint('autoheal_reliability_restore') != before:
                raise RuntimeError('Restored database content differs from source')
        finally:
            pg('dropdb', '-U', 'autoheal', 'autoheal_reliability_restore')
    restore_seconds = round(time.monotonic() - started, 2)
    # The original database and volume are preserved throughout the outage test.
    try:
        compose('stop', 'postgres')
        wait_for(lambda: request(BASE, '/healthz?ready=1')[0] == 503, 30)
        expected(request(BASE, '/healthz'), 200)
    finally:
        compose('start', 'postgres')
    started = time.monotonic()
    wait_for(lambda: request(BASE, '/healthz?ready=1')[0] == 200, 90)
    db_recovery = round(time.monotonic() - started, 2)
    started = time.monotonic()
    compose('restart', 'autoheal')
    wait_for(lambda: request(BASE, '/healthz?ready=1')[0] == 200, 120)
    restart_seconds = round(time.monotonic() - started, 2)
    if fingerprint('autoheal') != before:
        raise RuntimeError('Persistent table contents changed across restart')
    report = {'scope': 'disposable single-node staging; no HA or production SLA claim',
              'restore_all_tables_verified': True, 'tables': list(TABLES),
              'restore_drill_seconds': restore_seconds, 'outage_readiness_503': True,
              'database_ready_wait_seconds': db_recovery,
              'app_restart_to_ready_seconds': restart_seconds,
              'restart_data_integrity_verified': True, 'load': soak(credentials)}
    print(json.dumps(report, indent=2))
    Path(os.environ['RUNNER_TEMP'], 'autoheal-reliability.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    run()
