"""Owner-side OTLP JSON file adapter; sends only bounded span metadata to AutoHeal."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from workspace_operations import validate_spans

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def decode_otlp(payload):
    spans=[]
    for resource in payload.get('resourceSpans',[]):
        for scope in resource.get('scopeSpans',[]):
            for span in scope.get('spans',[]):
                start,end=int(span['startTimeUnixNano']),int(span['endTimeUnixNano'])
                parent=span.get('parentSpanId') or None
                if parent=='0'*16:parent=None
                spans.append(dict(trace_id=span['traceId'],span_id=span['spanId'],parent_span_id=parent,duration_ms=(end-start)/1_000_000,error=span.get('status',{}).get('code') in (2,'2','STATUS_CODE_ERROR')))
                if len(spans)>2000:raise ValueError('Limit each file to 2,000 spans.')
    if not spans:raise ValueError('No spans.')
    for i in range(0,len(spans),100):validate_spans({'spans':spans[i:i+100]})
    return spans

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True);parser.add_argument('file',type=Path)
    args=parser.parse_args();url=urlsplit(args.origin)
    if url.scheme!='https' or not url.hostname or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:parser.error('Use an HTTPS origin.')
    key=os.getenv('AUTOHEAL_SERVER_KEY','')
    if not key:parser.error('Set AUTOHEAL_SERVER_KEY privately.')
    if args.file.stat().st_size>8*1024*1024:parser.error('Trace file exceeds 8 MiB.')
    spans=decode_otlp(json.loads(args.file.read_text(encoding='utf-8')))
    opener=build_opener(ProxyHandler({}),NoRedirect())
    for i in range(0,len(spans),100):
        req=Request(args.origin.rstrip('/')+'/api/workspace/traces',data=json.dumps({'spans':spans[i:i+100]}).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+key},method='POST')
        with opener.open(req,timeout=20) as response:
            if response.status!=201:raise RuntimeError('Trace ingestion failed.')
    print('Submitted',len(spans),'sanitized spans. Use each registered service’s own key and trace export.')
if __name__=='__main__':main()
