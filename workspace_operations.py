"""Bounded, tenant-scoped trace ingestion and operational health summaries."""
import hashlib
import math
import re
import secrets
import time
from datetime import datetime, timezone
from collections import Counter
from security_controls import WindowLimiter

HEX32=re.compile(r'[0-9a-f]{32}')
HEX16=re.compile(r'[0-9a-f]{16}')
KEY=re.compile(r'ah_[A-Za-z0-9_-]{43}')

def validate_spans(payload):
    if not isinstance(payload,dict) or set(payload)!={'spans'} or not isinstance(payload['spans'],list) or not 1<=len(payload['spans'])<=100:
        raise ValueError('Submit 1–100 spans.')
    spans=[];seen=set()
    for s in payload['spans']:
        if not isinstance(s,dict) or set(s)!={'trace_id','span_id','parent_span_id','duration_ms','error'}:
            raise ValueError('Invalid span fields.')
        t,i,p=s['trace_id'],s['span_id'],s['parent_span_id']
        if not isinstance(t,str) or not HEX32.fullmatch(t) or not int(t,16) or not isinstance(i,str) or not HEX16.fullmatch(i) or not int(i,16):
            raise ValueError('Invalid trace or span id.')
        if p is not None and (not isinstance(p,str) or not HEX16.fullmatch(p) or not int(p,16) or p==i):
            raise ValueError('Invalid parent span id.')
        if type(s['duration_ms']) not in (int,float) or not math.isfinite(s['duration_ms']) or not 0<=s['duration_ms']<=600000 or type(s['error']) is not bool:
            raise ValueError('Invalid span duration or status.')
        if (t,i) in seen:raise ValueError('Duplicate span in batch.')
        seen.add((t,i));spans.append((t,i,p,float(s['duration_ms']),int(s['error'])))
    return spans

def summarize(rows):
    rows=list(rows)
    index={(r['trace_id'],r['span_id']):r for r in rows}
    edges=Counter(); alerts=Counter(); services={}
    for r in rows:
        ident=r['server_id'];stats=services.setdefault(ident,{'server_id':ident,'name':r['name'],'count':0,'errors':0,'durations':[]})
        stats['count']+=1;stats['errors']+=int(r['error']);stats['durations'].append(r['duration_ms'])
        if r['error']:alerts[(ident,r['name'],'span_error')]+=1
        if r['duration_ms']>=1000:alerts[(ident,r['name'],'slow_span')]+=1
        parent=index.get((r['trace_id'],r['parent_span_id']))
        if parent and parent['server_id']!=ident:edges[(parent['server_id'],parent['name'],ident,r['name'])]+=1
    health=[]
    for stats in services.values():
        durations=sorted(stats.pop('durations'));count=stats['count']
        health.append({**stats,'success_pct':round(100*(count-stats['errors'])/count,2),'p95_ms':durations[max(0,math.ceil(.95*count)-1)]})
    return dict(dependencies=[dict(source_id=a,source=b,target_id=c,target=d,observations=n) for (a,b,c,d),n in edges.most_common()],alerts=[dict(server_id=i,server=name,type=kind,count=n) for (i,name,kind),n in alerts.most_common()],services=health,span_count=len(rows),note='Latest retained spans in the past 24 hours; observed dependencies and span success are not an SLA or proof of causality.')

def register_operations_routes(router,request,jsonify,store,wid,locked,audit):
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS workspace_trace_spans (id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL, server_id TEXT NOT NULL, trace_id TEXT NOT NULL, span_id TEXT NOT NULL, parent_span_id TEXT, duration_ms DOUBLE PRECISION NOT NULL, error INTEGER NOT NULL, received BIGINT NOT NULL, UNIQUE(workspace_id,trace_id,span_id))')
        db.execute('CREATE INDEX IF NOT EXISTS workspace_trace_scope ON workspace_trace_spans(workspace_id,received)')
    writes=WindowLimiter(12,60)
    reads=WindowLimiter(30,60)
    def error(message,status):return jsonify(error=message),status
    @router.post('/api/workspace/traces')
    def ingest_traces():
        header=request.headers.get('authorization','')
        key=header[7:] if header.startswith('Bearer ') else ''
        if not KEY.fullmatch(key):return error('Valid server key required.',401)
        try: spans=validate_spans(request.get_json())
        except (ValueError,OverflowError) as exc:return error(str(exc),400)
        digest=hashlib.sha256(key.encode()).hexdigest()
        try:
            with store.connect() as db:
                identity=db.execute('SELECT id,workspace_id FROM workspace_servers WHERE key_hash=? AND revoked=0',(digest,)).fetchone()
                if not identity:return error('Valid server key required.',401)
                w,s=identity['workspace_id'],identity['id']
                if writes.hit(s) is not None:return error('Trace rate limit reached.',429)
                if not locked(db,w) or not db.execute('SELECT id FROM workspace_servers WHERE id=? AND workspace_id=? AND key_hash=? AND revoked=0',(s,w,digest)).fetchone():
                    return error('Valid server key required.',401)
                accepted=0;now=int(time.time())
                for t,i,p,d,e in spans:
                    existing=db.execute('SELECT server_id,parent_span_id,duration_ms,error FROM workspace_trace_spans WHERE workspace_id=? AND trace_id=? AND span_id=?',(w,t,i)).fetchone()
                    if existing:
                        if (existing['server_id'],existing['parent_span_id'],existing['duration_ms'],existing['error'])!=(s,p,d,e):raise ValueError('Conflicting span identity.')
                    else:
                        db.execute('INSERT INTO workspace_trace_spans VALUES(?,?,?,?,?,?,?,?,?)',(secrets.token_hex(16),w,s,t,i,p,d,e,now));accepted+=1
                db.execute('DELETE FROM workspace_trace_spans WHERE workspace_id=? AND received<?',(w,now-86400))
                db.execute('DELETE FROM workspace_trace_spans WHERE workspace_id=? AND id IN (SELECT id FROM workspace_trace_spans WHERE workspace_id=? ORDER BY received DESC,id DESC LIMIT 10000 OFFSET 2000)',(w,w))
                db.execute('UPDATE workspace_servers SET last_seen=? WHERE id=? AND workspace_id=?',(datetime.now(timezone.utc).isoformat(timespec='seconds'),s,w))
            return jsonify(accepted=accepted),201
        except ValueError:return error('Conflicting span identity.',409)
    @router.get('/api/workspace/operations')
    def operations():
        w=wid()
        if not w:return error('Workspace sign-in required.',403)
        if reads.hit(w) is not None:return error('Operations rate limit reached.',429)
        with store.connect() as db:
            rows=[dict(r) for r in db.execute('SELECT t.*,s.name FROM workspace_trace_spans t JOIN workspace_servers s ON s.id=t.server_id AND s.workspace_id=t.workspace_id WHERE t.workspace_id=? AND t.received>=? ORDER BY t.received DESC,t.id DESC LIMIT 2000',(w,int(time.time())-86400))]
        return jsonify(**summarize(rows))
