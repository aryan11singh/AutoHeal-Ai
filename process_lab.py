"""Own and probe a real application child process. No arbitrary PID or command input."""
import atexit
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import sys
import threading
import time
import psutil

WORKER=Path(__file__).with_name('lab_worker.py').resolve()

class ProcessLab:
    def __init__(self):
        self.lock=threading.RLock();self.child=None;self.state='stopped';self.responses=None;self.reader=None;self.last_latency=None;self.last_pid=None;self.exit_code=None;self.registered=False;self.probe_ok=False
    @staticmethod
    def _read(child,queue):
        for line in child.stdout:
            try: queue.put_nowait(json.loads(line))
            except (ValueError,TypeError): pass
    def _launch(self):
        self._dispose()
        flags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0
        # Keep database/operator credentials out of the owned child environment.
        child_env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','LANG','LC_ALL'}}
        # Windows venv launchers can spawn an interpreter with a different PID.
        # The standalone worker has only stdlib dependencies, so launch the
        # verified base interpreter directly and keep PID verification intact.
        interpreter=getattr(sys,'_base_executable',sys.executable) if os.name=='nt' else sys.executable
        self.child=subprocess.Popen([interpreter,'-u',str(WORKER)],env=child_env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',bufsize=1,creationflags=flags)
        self.last_pid=self.child.pid;self.exit_code=None;self.responses=Queue();self.reader=threading.Thread(target=self._read,args=(self.child,self.responses),daemon=True);self.reader.start()
        if not self.registered: atexit.register(self.close);self.registered=True
        self.state='healthy';self._probe()
        if not self.probe_ok:self.state='failed';self._dispose()
    def _probe(self):
        self.probe_ok=False;self.last_latency=None
        if not self.child or self.child.poll() is not None:
            if self.child: self.exit_code=self.child.returncode
            if self.state in ('healthy','degraded'):self.state='failed'
            return
        started=time.perf_counter()
        try:
            self.child.stdin.write('health\n');self.child.stdin.flush();response=self.responses.get(timeout=2)
            self.probe_ok=response.get('healthy') is True and response.get('pid')==self.child.pid and response.get('result')=='mock-order-accepted'
            self.last_latency=round((time.perf_counter()-started)*1000,3)
        except (OSError,Empty,ValueError): pass
        if not self.probe_ok:self.state='failed'
    def _dispose(self):
        child=self.child
        if child is None:return
        if child.poll() is None:
            try: child.stdin.write('stop\n');child.stdin.flush();child.wait(timeout=2)
            except (OSError,ValueError,subprocess.TimeoutExpired):
                child.terminate()
                try:child.wait(timeout=2)
                except subprocess.TimeoutExpired:child.kill();child.wait(timeout=2)
        self.exit_code=child.returncode
        try:child.stdin.close()
        except OSError:pass
        if self.reader:self.reader.join(timeout=2)
        try:child.stdout.close()
        except OSError:pass
        self.child=None;self.reader=None
    def _snapshot(self):
        child=self.child
        alive=child is not None and child.poll() is None
        rss=0
        if alive:
            try:rss=psutil.Process(child.pid).memory_info().rss
            except psutil.Error:pass
        elif child:
            self.exit_code=child.returncode
            if self.state in ('healthy','degraded'):self.state='failed';self.probe_ok=False
        return dict(state=self.state,pid=child.pid if alive else None,previous_pid=self.last_pid,exit_code=self.exit_code,rss_bytes=rss,probe_latency_ms=self.last_latency,probe_ok=bool(alive and self.probe_ok),mode='owned_child_process')
    def status(self,probe=False):
        with self.lock:
            if probe and self.state in ('healthy','degraded'):self._probe()
            return self._snapshot()
    def action(self,action):
        with self.lock:
            self._snapshot()
            allowed={'start':('stopped',),'crash':('healthy','degraded'),'degrade':('healthy',),'approve':('failed','degraded'),'recover':('approved',)}
            if action not in (*allowed,'stop'):return {'error':'Unknown owned-process action.'},400
            if action!='stop' and self.state not in allowed[action]:return {'error':f'{action} requires state {" or ".join(allowed[action])}.','state':self.state},409
            if action in ('start','recover'):
                try:self._launch()
                except OSError:self.state='failed';self.probe_ok=False
                return self._snapshot(),200 if self.state=='healthy' else 503
            if action=='degrade':
                try:self.child.stdin.write('degrade\n');self.child.stdin.flush();self.state='degraded';self._probe()
                except (OSError,ValueError):self.state='failed';self.probe_ok=False
                return self._snapshot(),200 if self.state=='degraded' else 503
            if action=='crash':
                try:self.child.stdin.write('crash\n');self.child.stdin.flush();self.child.wait(timeout=3)
                except (OSError,subprocess.TimeoutExpired):return {'error':'Controlled child crash did not complete.'},503
                self.state='failed';self.probe_ok=False;self.last_latency=None;self.exit_code=self.child.returncode
            elif action=='approve':self.state='approved'
            else:self.close()
            return self._snapshot(),200
    def close(self):
        with self.lock:self._dispose();self.state='stopped';self.probe_ok=False;self.last_latency=None
