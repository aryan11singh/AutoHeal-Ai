"""Optional, local Ollama text advisor. It cannot execute tools or change state."""
import json
import re
from urllib.request import Request, build_opener, HTTPRedirectHandler

URL='http://127.0.0.1:11434/api/chat'
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def local_advisor(model):
    if not model:return None
    if not re.fullmatch(r'[A-Za-z0-9_./:-]{1,100}',model): raise ValueError('Invalid local model name.')
    def advise(evidence):
        payload={'model':model,'stream':False,'options':{'num_predict':220,'temperature':0.2},'messages':[
            {'role':'system','content':'You are an AIOps investigation advisor. Explain the supplied evidence and allowlisted plan, suggest read-only investigation steps, and state uncertainty. Never generate commands, credentials, or executable code. No tools or actions are available.'},
            {'role':'user','content':json.dumps(evidence)}]}
        req=Request(URL,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        with build_opener(NoRedirect()).open(req,timeout=20) as resp:
            content=resp.read(65537)
            if len(content)>65536: raise ValueError('Advisor response too large.')
        result=json.loads(content)['message']['content']
        if not isinstance(result,str) or not result.strip(): raise ValueError('Empty advisor response.')
        return result.strip()[:3000]
    return advise
