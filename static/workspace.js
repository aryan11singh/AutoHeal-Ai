'use strict';
const el=id=>document.getElementById(id);
let busy=false;
let current=null;
let lastReport=null;
const base='/api/workspace/';
async function api(path,body){
  const r=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.status===401){location.assign('/login');throw Error('Session expired');}
  const data=await r.json();if(!r.ok)throw Error(data.error||'Request failed');return data;
}
function message(s,error=false){el('message').textContent=s;el('message').className=error?'error':'';el('message').hidden=!s;}
function tr(values){const row=document.createElement('tr');for(const value of values){const cell=document.createElement('td');if(value instanceof Node)cell.append(value);else cell.textContent=String(value??'—');row.append(cell);}return row;}
function rows(id,list,n,empty){const body=el(id);body.replaceChildren(...list);if(!list.length){const row=tr([empty]);row.firstChild.colSpan=n;body.append(row);}}
function action(name,fn){const b=document.createElement('button');b.type='button';b.dataset.busyAction='';b.textContent=name;b.disabled=busy;b.addEventListener('click',()=>perform(fn));return b;}
async function perform(fn){if(busy)return;busy=true;document.querySelectorAll('button[data-busy-action]').forEach(b=>b.disabled=true);message('');try{await fn();await refresh();}catch(e){message(e.message,true);}finally{busy=false;if(current)render(current);}}
function render(d){
  current=d;renderAccess(d);el('workspace').textContent=d.workspace;el('identity').textContent=d.username+' · '+(d.is_owner?'Workspace owner':d.role);el('server-count').textContent=d.servers.length;
  el('incident-count').textContent=d.incidents.filter(i=>i.status!=='resolved').length;el('resolved-count').textContent=d.incidents.filter(i=>i.status==='resolved').length;
  const last=d.samples.find(s=>s.server_id);el('cpu').textContent=last?last.payload.cpu.toFixed(1)+'%':'—';
  const names=new Map(d.servers.map(s=>[s.id,s.name]));
  rows('server-rows',d.servers.map(s=>{const buttons=document.createElement('div');buttons.className='actions';if(d.is_owner&&!s.revoked){buttons.append(action('Rotate key',async()=>{if(confirm('Rotate this server key? Update the agent immediately.')){const r=await api(base+'servers/'+s.id+'/rotate',{});el('api-key').value=r.api_key;el('key-panel').hidden=false;el('agent-command').textContent='Update AUTOHEAL_SERVER_KEY on the owned server.';message('Old key revoked; copy the new key.');}}));buttons.append(action('Revoke key',async()=>{if(confirm('Revoke this server key?')){await api(base+'servers/'+s.id+'/revoke',{});message('Server key revoked.');}}));}return tr([s.name,s.revoked?'Revoked':s.last_seen?'Reporting':'Waiting for agent',s.last_seen,buttons]);}),4,'No servers yet. Register one to begin.');
  rows('incident-rows',d.incidents.map(i=>{const ac=document.createElement('div');ac.className='actions';ac.append(action('Investigate',async()=>{const r=await api(base+'incidents/'+i.id+'/investigation');showInvestigation(r);document.getElementById('intelligence').scrollIntoView({block:'start'});}));if(i.scenario){ac.append(action('Plan',async()=>{const p=await api(base+'incidents/'+i.id+'/plan');el('plan').textContent=JSON.stringify(p,null,2);el('plan').hidden=false;}));if(i.status==='open'&&d.is_owner)ac.append(action('Approve',async()=>{await api(base+'incidents/'+i.id+'/approve',{});message('Approved.');}));if(i.status==='approved'&&d.is_owner)for(const a of ['recover','rollback-test'])ac.append(action(a==='recover'?'Recover':'Test rollback',async()=>{const r=await api(base+'incidents/'+i.id+'/'+a,{});message('Sandbox result: '+r.status);}));}else ac.append(document.createTextNode(' Investigation only'));return tr([i.title,i.scenario?'Simulation':names.get(i.server_id)||'Server',i.status,i.recommendation,ac]);}),5,'No incidents detected.');
  rows('correlation-rows',(d.intelligence?.groups||[]).map(g=>tr([g.title,names.get(g.server_id)||'Server',g.count,g.first_seen,g.last_seen])),5,'No related open real-server alerts.');
  rows('dependency-rows',(d.operations?.dependencies||[]).map(e=>tr([e.source,e.target,e.observations])),3,'No observed cross-service trace dependencies.');
  rows('slo-rows',(d.operations?.services||[]).map(e=>tr([e.name,e.count,e.success_pct,e.p95_ms])),4,'No trace observations.');
  rows('alert-rows',(d.operations?.alerts||[]).map(e=>tr([e.server,e.type,e.count])),3,'No trace alerts.');
  rows('sample-rows',d.samples.map(s=>tr([s.received,s.server_id?names.get(s.server_id)||'Server':'Simulation',s.payload.cpu+'%',s.payload.memory+'%',s.payload.latency,s.payload.errors,s.anomaly?'Yes':'No'])),7,'No telemetry yet.');
  if(d.logs?.length&&el('log-result').hidden){el('log-result').textContent=JSON.stringify(d.logs[0].summary,null,2);el('log-result').hidden=false;}
  rows('audit-rows',d.audit.map(a=>tr([a.received,a.action,a.detail])),3,'No audit events yet.');
}
function showInvestigation(r){
  lastReport=r;el('download-report').disabled=false;
  const i=r.investigation,p=r.postmortem,m=i.model_explanation;
  const lines=[i.title+' | '+i.source+' | '+i.status+' | Incident '+i.incident_id,'',...i.investigation_steps.map(s=>s.stage.toUpperCase()+': '+s.finding),'','Evidence samples: '+i.evidence.samples.length,...i.evidence.samples.map(s=>s.received+' · CPU '+s.payload.cpu+'% · memory '+s.payload.memory+'% · latency '+s.payload.latency+' ms · errors '+s.payload.errors+'%'),...i.evidence.log_aggregates.map(l=>l.received+' · '+l.scope+' · '+l.patterns.map(p=>p.type+' ('+p.count+')').join(', ')),'','Model explanation: '+m.status];
  if(m.status==='available')lines.push(m.method,...m.features.map(f=>f.feature+': observed '+f.observed+', reference '+f.reference+', score change '+f.score_change),m.note);else lines.push(m.reason);
  lines.push('','Retrieved runbooks:',...(i.runbooks||[]).map(b=>b.title+' ['+b.id+']: '+b.guidance));
  lines.push('','Postmortem: '+p.resolution,p.follow_up,'',i.note);
  if(i.narration)lines.push('','Local advisory narration: '+i.narration.status,i.narration.text||'',i.narration.note||'');
  el('investigation-result').textContent=lines.join('\n');
}
async function refresh(){const d=await api(base+'overview');d.jobs=(await api(base+'recovery/jobs')).jobs;d.intelligence=await api(base+'intelligence');d.operations=await api(base+'operations');d.mfa=await api(base+'mfa/status');d.policies=(await api(base+'recovery/policy')).policies;if(d.is_owner){d.team=(await api(base+'team')).members;}render(d);}
el('server-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'servers',{name:el('server-name').value});el('api-key').value=r.api_key;el('key-panel').hidden=false;el('agent-command').textContent='python workspace_agent.py --cloud '+location.origin+' --probe http://127.0.0.1:8080/health --interval 60';el('server-name').value='';message('Server registered. Copy the key now.');});});
el('copy-key').addEventListener('click',async()=>{try{await navigator.clipboard.writeText(el('api-key').value);message('Server key copied.');}catch{el('api-key').select();message('Copy the selected key manually.');}});
el('simulate-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'simulate',{scenario:el('scenario').value});message(r.incident_limit_reached?'Incident limit reached.':'Simulation recorded.');});});
el('logs-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'logs',{entries:JSON.parse(el('logs-input').value)});el('log-result').textContent=JSON.stringify(r.summary,null,2);el('log-result').hidden=false;message('Private aggregate saved.');});});
el('refresh').addEventListener('click',()=>perform(refresh));
el('logout').addEventListener('click',async()=>{try{await api('/auth/logout',{});location.assign('/login');}catch(e){message(e.message,true);}});

function renderAccess(d){
  const owner=!!d.is_owner;
  el('team').hidden=!owner;el('security').hidden=false;
  el('server-form').hidden=!owner;
  el('simulate-form').hidden=!owner&&d.role!=='operator';
  el('logs-form').hidden=!owner&&d.role!=='operator';
  {
    const m=d.mfa||{};
    el('mfa-status').textContent=m.enabled?'Authenticator MFA enabled':m.available?'Authenticator MFA not enabled':'MFA setup unavailable: configure the service encryption key.';
    el('mfa-controls').hidden=!m.available||m.enabled;
    el('codes-form').hidden=!m.verified;
    if(owner)rows('team-rows',(d.team||[]).map(i=>tr([i.username,i.role,i.revoked?'Revoked':'Active',i.revoked?'-':action('Revoke member',async()=>{if(confirm('Revoke this member?')){await api(base+'team/revoke',{username:i.username});message('Member revoked.');}})])),4,'No invited members.');
  }
  const can=owner&&d.remote_enabled&&d.mfa_verified;
  el('remote-status').textContent=can?'Remote recovery is enabled. Explicit approval is required.':'Remote actions require service opt-in and an MFA-verified owner.';
  el('remote-form').hidden=!can;el('policy-form').hidden=!can;
  const select=el('remote-server'), previous=select.value;
  select.replaceChildren(...d.servers.filter(s=>!s.revoked).map(s=>{const o=document.createElement('option');o.value=s.id;o.textContent=s.name;return o;}));
  if([...select.options].some(o=>o.value===previous))select.value=previous;
  el('remote-form').querySelector('button').disabled=select.options.length===0;
  const ps=el('policy-server'),old=ps.value;ps.replaceChildren(...[...select.options].map(o=>o.cloneNode(true)));if([...ps.options].some(o=>o.value===old))ps.value=old;
  el('policy-form').querySelector('button').disabled=ps.options.length===0;const policy=(d.policies||[]).find(p=>p.server_id===ps.value);el('policy-enabled').checked=policy?!!policy.enabled:true;el('policy-cooldown').value=policy?policy.cooldown_seconds:0;
  const names=new Map(d.servers.map(s=>[s.id,s.name]));
  rows('remote-rows',(d.jobs||[]).map(j=>tr([names.get(j.server_id)||'Server',j.action,j.status,can&&j.status==='proposed'?action('Approve restart',async()=>{if(confirm('Approve restart of the enrolled service? It may cause downtime.')){await api(base+'recovery/jobs/'+j.id+'/approve',{});message('Approved. Waiting for agent.');}}):'-'])),4,'No remote recovery jobs.');
}
el('mfa-start').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'mfa/start',{password:el('mfa-password').value});el('mfa-secret').textContent=r.secret;el('mfa-enrollment').hidden=false;});});
el('mfa-confirm').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{await api(base+'mfa/confirm',{password:el('mfa-password').value,code:el('mfa-code').value});el('mfa-secret').textContent='';el('mfa-password').value='';location.assign('/login');});});
el('invite-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{const r=await api(base+'team/invite',{role:el('invite-role').value});el('invite-token').value=r.invite;el('invite-panel').hidden=false;});});
el('remote-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{await api(base+'recovery/jobs',{server_id:el('remote-server').value,action:'restart'});message('Restart proposed. Approve separately to execute.');});});

el('codes-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{if(!confirm('Generate recovery codes? Any prior codes will be invalidated.'))return;const r=await api(base+'security/recovery-codes',{password:el('codes-password').value});el('codes-password').value='';el('recovery-codes').textContent=r.codes.join('\n');el('recovery-codes').hidden=false;message('Save these private codes now; they are not shown again.');});});
el('policy-form').addEventListener('submit',e=>{e.preventDefault();perform(async()=>{await api(base+'recovery/policy',{server_id:el('policy-server').value,enabled:el('policy-enabled').checked,cooldown_seconds:Number(el('policy-cooldown').value)});message('Recovery policy saved. Pending approvals were invalidated.');});});
el('policy-server').addEventListener('change',()=>{const p=(current?.policies||[]).find(p=>p.server_id===el('policy-server').value);el('policy-enabled').checked=p?!!p.enabled:true;el('policy-cooldown').value=p?p.cooldown_seconds:0;});
el('download-report').addEventListener('click',()=>{if(!lastReport)return;const url=URL.createObjectURL(new Blob([JSON.stringify(lastReport,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='autoheal-private-investigation.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
refresh().catch(e=>message(e.message,true));setInterval(()=>{if(!busy)refresh().catch(e=>message(e.message,true));},30000);
