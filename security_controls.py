"""Bounded native ASGI boundary protections (single-worker staging scope)."""
import json
import math
import time
from threading import Lock

class WindowLimiter:
    """Fixed-window per-peer counters, bounded memory and fail-closed at capacity."""
    def __init__(self,limit,seconds,max_clients=4096,clock=time.monotonic):
        if min(limit,seconds,max_clients)<=0:raise ValueError('Invalid limiter settings')
        self.limit=limit;self.seconds=seconds;self.max_clients=max_clients;self.clock=clock;self.lock=Lock();self.entries={}
    def _prune(self,now):
        self.entries={k:v for k,v in self.entries.items() if v[0]>now}
    def _wait(self,key,now):
        entry=self.entries.get(key)
        return max(1,math.ceil(entry[0]-now)) if entry and entry[0]>now and entry[1]>=self.limit else None
    def blocked(self,key):
        with self.lock:
            now=self.clock();wait=self._wait(key,now)
            if wait is not None:return wait
            if key not in self.entries and len(self.entries)>=self.max_clients:
                self._prune(now)
                if len(self.entries)>=self.max_clients:return max(1,math.ceil(min(v[0] for v in self.entries.values())-now))
            return None
    def hit(self,key):
        with self.lock:
            now=self.clock();wait=self._wait(key,now)
            if wait is not None:return wait
            entry=self.entries.get(key)
            if not entry or entry[0]<=now:
                if len(self.entries)>=self.max_clients:self._prune(now)
                if len(self.entries)>=self.max_clients:return max(1,math.ceil(min(v[0] for v in self.entries.values())-now))
                self.entries[key]=(now+self.seconds,1)
            else:self.entries[key]=(entry[0],entry[1]+1)
            return None

def _object(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('Duplicate JSON key')
        result[k]=v
    return result

def _float(text):
    f=float(text)
    if not math.isfinite(f):raise ValueError('Nonfinite JSON number')
    return f

def _constant(_):raise ValueError('Nonfinite JSON number')

def strict_json(body):
    data=json.loads(body.decode('utf-8'),object_pairs_hook=_object,parse_float=_float,parse_constant=_constant)
    if not isinstance(data,dict):raise ValueError('JSON object required')
    stack=[(data,0)]
    while stack:
        value,depth=stack.pop()
        if depth>32:raise ValueError('JSON nesting too deep')
        if isinstance(value,dict):
            for k,v in value.items():k.encode('utf-8');stack.append((v,depth+1))
        elif isinstance(value,list):stack.extend((v,depth+1) for v in value)
        elif isinstance(value,str):value.encode('utf-8')
    return data
