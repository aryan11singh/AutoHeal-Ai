'use strict';
const el=id=>document.getElementById(id);
let busy=false;
let current=null;
const base='/api/workspace/';
async function api(path,body){
  const r=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.status===401){location.assign('/login');throw Error('Session expired');}
  const data=await r.json();if(!r.ok)throw Error(data.error||'Request failed');return data;
}
function message(s,error=false){el('message').textContent=s;el('message').className=error?'error':'';el('message').hidden=!s;}
function tr(values){const row=document.createElement('tr');for(const value of values){const cell=document.createElement('td');if(value instanceof Node)cell.append(value);else cell.textContent=String(value??'-');row.append(cell);}return row;}
function rows(id,list,n,empty){const body=el(id);body.replaceChildren(...list);if(!list.length){const row=tr([empty]);row.firstChild.colSpan=n;body.append(row);}}
function action(name,fn){const b=document.createElement('button');b.type='button';b.textContent=name;b.disabled=busy;b.addEventListener('click',()=>perform(fn));return b;}
async function perform(fn){if(busy)return;busy=true;message('');try{await fn();await refresh();}catch(e){message(e.message,true);}finally{busy=false;if(current)render(current);}}
function render(d){
  current=d;el('workspace').textContent=d.workspace;el('identity').textContent=d.username+' � Workspace operator';el('server-count').textContent=d.servers.length;
  el('incident-count').textContent=d.incidents.filter(i=>i.status!=='resolved').length;el('resolved-count').textContent=d.incidents.filter(i=>i.status==='resolved').length;
  const last=d.samples.find(s=>s.server_id);el('cpu').textContent=last?last.payload.cpu.toFixed(1)+'%':'-';
  const names=new Map(d.servers.map(s=>[s.id,s.name]));
  rows('server-rows',d.servers.map(s=>tr([s.name,s.revoked?'Revoked':s.last_seen?'Reporting':'Waiting for agent',s.last_seen,s.revoked?'-':action('Revoke key',async()=>{if(confirm('Revoke this server key?')){await api(base+'servers/'+s.id+'/revoke',{});message('Server key revoked.');}})])),4,'No servers yet. Register one to begin.');
  rows('incident-rows',d.incidents.map(i=>{const ac=document.createElement('div');ac.className='actions';if(i.scenario){ac.append(action('Plan',async()=>{const p=await api(base+'incidents/'+i.id+'/plan');el('plan').textContent=JSON.stringify(p,null,2);el('plan').hidden=false;}));if(i.status==='open')ac.append(action('Approve',async()=>{await api(base+'incidents/'+i.id+'/approve',{});message('Approved.');}));if(i.status==='approved')for(const a of ['recover','rollback-test'])ac.append(action(a==='recover'?'Recover':'Test rollback',async()=>{const r=await api(base+'incidents/'+i.id+'/'+a,{});message('Sandbox result: '+r.status);}));}else ac.textContent='Investigation only';return tr([i.title,i.scenario?'Simulation':names.get(i.server_id)||'Server',i.status,i.recommendation,ac]);}),5,'No incidents detected.');
  rows('sample-rows',d.samples.map(s=>tr([s.received,s.server_id?names.get(s.server_id)||'Server':'Simulation',s.payload.cpu+'%',s.payload.memory+'%',s.payload.latency,s.payload.errors,s.anomaly?'Yes':'No'])),7,'No telemetry yet.');
  if(d.logs?.length&&el('log-result').hidden){el('log-result').textContent=JSON.stringify(d.logs[0].summary,null,2);el('log-result').hidden=false;}
  rows('audit-rows',d.audit.map(a=>tr([a.received,a.action,a.detail])),3,'No audit events yet.');
}
async function refresh(){render(await api(base+'overview'));}
el('server-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'servers',{name:el('server-name').value});el('api-key').value=r.api_key;el('key-panel').hidden=false;el('agent-command').textContent='python workspace_agent.py --cloud '+location.origin+' --probe http://127.0.0.1:8080/health --interval 60';el('server-name').value='';message('Server registered. Copy the key now.');});});
el('copy-key').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(el('api-key').value);message('Server key copied.');}catch{el('api-key').select();message('Copy the selected key manually.');}});
el('simulate-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'simulate',{scenario:el('scenario').value});message(r.incident_limit_reached?'Incident limit reached.':'Simulation recorded.');});});
el('logs-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'logs',{entries:JSON.parse(el('logs-input').value)});el('log-result').textContent=JSON.stringify(r.summary,null,2);el('log-result').hidden=false;message('Private aggregate saved.');});});
el('refresh').addEventListener('click',()=>perform(refresh));
el('logout').addEventListener('click',async()=>{try{await api('/auth/logout',{});location.assign('/login');}catch(e){message(e.message,true);}});
refresh().catch(e=>message(e.message,true));setInterval(()=>{if(!busy)refresh().catch(e=>message(e.message,true));},30000);

