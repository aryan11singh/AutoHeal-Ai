"""Bounded local ASGI read-load smoke test; not a production SLA benchmark."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import base64
import json
import socket
import tempfile
import time
from threading import Thread
from urllib.request import Request,urlopen
from uvicorn import Config,Server
from fastapi_app import create_fastapi_app
import numpy as np

def run():
    with tempfile.TemporaryDirectory() as d:
        app=create_fastapi_app(Path(d)/'load.db',operator_password='local-load-test-password')
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=Server(Config(app,host='127.0.0.1',port=port,log_level='warning'))
        thread=Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            else:raise RuntimeError('ASGI startup failed')
            auth='Basic '+base64.b64encode(b'operator:local-load-test-password').decode()
            def one(i):
                started=time.perf_counter()
                path='/api/overview' if i%2 else '/api/model/health'
                req=Request(f'http://127.0.0.1:{port}'+path,headers={'Authorization':auth})
                with urlopen(req,timeout=15) as res:
                    assert res.status==200
                    assert isinstance(json.load(res),dict)
                return (time.perf_counter()-started)*1000
            started=time.perf_counter()
            with ThreadPoolExecutor(max_workers=8) as pool:times=list(pool.map(one,range(200)))
            result={'requests':len(times),'errors':0,'concurrency':8,'p50_ms':round(float(np.percentile(times,50)),2),'p95_ms':round(float(np.percentile(times,95)),2),'elapsed_s':round(time.perf_counter()-started,2),'scope':'Local SQLite ASGI read-only smoke test; not production capacity'}
            print(json.dumps(result,indent=2))
            return result
        finally:
            server.should_exit=True;thread.join(15);sock.close()
if __name__=='__main__':run()
