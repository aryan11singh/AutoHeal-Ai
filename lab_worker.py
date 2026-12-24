"""Bounded standalone child application used by the process lab."""
import json
import os
import sys
import time

latency_seconds=0.0

for line in sys.stdin:
    command=line.strip()
    if command=='health':
        if latency_seconds: time.sleep(latency_seconds)
        print(json.dumps({'healthy':True,'pid':os.getpid(),'service':'isolated-order-worker','result':'mock-order-accepted'}),flush=True)
    elif command=='degrade':
        # Bounded fault injection: adds 40 milliseconds to this worker only.
        latency_seconds=.04
    elif command=='crash':
        # Intentional fault injection into this child only.
        os._exit(42)
    elif command=='stop':
        break
    else:
        print(json.dumps({'healthy':False,'error':'unsupported request'}),flush=True)
