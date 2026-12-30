"""Disposable Linux Docker fixture only. No access to user containers."""
import json
import subprocess
import tempfile
import time
from pathlib import Path
from workspace_agent import RecoveryPolicy, healthy

def docker(*args):
    return subprocess.check_output(['docker',*args],text=True,timeout=90).strip()

def main():
    image='python:3.12-alpine'
    ids=[]
    try:
        docker('pull',image)
        healthy_cmd='from http.server import HTTPServer,SimpleHTTPRequestHandler; HTTPServer(("0.0.0.0",8080),SimpleHTTPRequestHandler).serve_forever()'
        failed_cmd='from http.server import HTTPServer,BaseHTTPRequestHandler; H=type("H",(BaseHTTPRequestHandler,),{"do_GET":lambda s:(s.send_response(503),s.end_headers())}); HTTPServer(("0.0.0.0",8080),H).serve_forever()'
        def create(port,command,start):
            args=['run','-d'] if start else ['create']
            ident=docker(*args,'--label','com.autoheal.recovery=enabled','-p',f'127.0.0.1:{port}:8080',image,'python','-c',command)
            ids.append(ident)
            return ident
        with tempfile.TemporaryDirectory() as folder:
            primary=create(18880,healthy_cmd,True)
            p=RecoveryPolicy(primary,None,Path(folder)/'journal1.db')
            assert healthy('http://127.0.0.1:18880/')
            job=lambda id: {'id':id*32,'action':'restart','expires':int(time.time())+120,'lease':'l'*43}
            assert p.execute(job('a'),'http://127.0.0.1:18880/')=='succeeded'
            unhealthy=create(18881,failed_cmd,True)
            standby=create(18881,healthy_cmd,False)
            p=RecoveryPolicy(unhealthy,standby,Path(folder)/'journal2.db')
            assert p.execute(job('b'),'http://127.0.0.1:18881/')=='rolled_back'
            assert healthy('http://127.0.0.1:18881/')
            assert json.loads(docker('inspect',unhealthy))[0]['State']['Running'] is False
            print('Disposable real Docker restart and standby rollback passed.')
    finally:
        for ident in ids:
            subprocess.run(['docker','rm','-f',ident],check=False,capture_output=True,timeout=30)
if __name__=='__main__':main()

