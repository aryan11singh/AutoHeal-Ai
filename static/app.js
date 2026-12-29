'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => `${Math.round(n)}%`;
const date = s => new Date(s).toLocaleString();
let busy = false;
let authMode = '';
function setBusy(value){busy=value;document.querySelector("main").setAttribute("aria-busy",String(value));}
async function api(path, body) {
  const options = body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
  const response = await fetch(path,options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function notice(message,error=false){const n=$('notice');n.textContent=message;n.classList.toggle('error',error);n.hidden=false;}
function renderChart(samples){
  $('chart-empty').hidden=!!samples.length;
  if(!samples.length){$('graph').replaceChildren();return;}
  const w=640,h=190,x=i=>samples.length===1?w/2:8+i*(w-16)/(samples.length-1),y=n=>h-(Math.max(0,Math.min(100,n))/100)*(h-6)-3;
  const series = (key,color) => `<polyline points="${samples.map((s,i)=>`${x(i)},${y(s.payload[key])}`).join(' ')}" fill="none" stroke="${color}" stroke-width="2.5" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>${samples.map((s,i)=>`<circle cx="${x(i)}" cy="${y(s.payload[key])}" r="3" fill="${color}"><title>${esc(key)}: ${esc(s.payload[key])}% (${esc(s.mode)})</title></circle>`).join('')}`;
  $('graph').innerHTML=`<svg role="img" aria-label="Sample CPU and memory percentages (zero to 100)" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${series('cpu','#58e2c3')}${series('memory','#719dff')}</svg>`;
}
function render(data){
  for(const k of ['cpu','memory']){$(k).textContent=fmt(data.live_host[k]);$(`${k}-bar`).style.width=fmt(data.live_host[k]);}
  authMode=data.auth_mode;
  $('sign-out').hidden=!['sso','web'].includes(authMode);
  $('runtime-status').textContent=`Storage: ${data.database} | Role: ${data.role} | ${data.advisor_enabled?'Local LLM enabled':'Local LLM off'}`;
  $('open').textContent=(data.counts.open||0)+(data.counts.approved||0);$('resolved').textContent=data.counts.resolved||0;
  $('incident-count').textContent=`${data.incidents.length} recent incidents`;
  $('incident-rows').innerHTML=data.incidents.length?data.incidents.map(i=>{
    let button=i.mode==='simulation'&&i.status==='open'?`<button class="secondary" data-id="${i.id}" data-action="approve">Approve</button>`:i.mode==='simulation'&&i.status==='approved'?`<button class="primary" style="margin:0" data-id="${i.id}" data-action="recover">Recover</button>`:i.status==='resolved'?'� Validated':'Manual investigation';
    if(i.mode==='simulation'&&i.status!=='resolved') button+=` <button class="secondary" data-id="${i.id}" data-action="plan">Plan</button>`;
    if(data.advisor_enabled&&i.mode==='simulation') button+=` <button class="secondary" data-id="${i.id}" data-action="advice">AI advice</button>`;
    if(i.mode==='simulation'&&i.status==='approved') button+=` <button class="secondary" data-id="${i.id}" data-action="rollback-test">Test rollback</button>`;
    if(data.role==='viewer') button='Read only';
    return `<tr><td><strong>#${i.id} � ${esc(i.title)}</strong><small>${esc(date(i.created))}</small><br><small>ML score: ${esc(i.score)}</small></td><td>${esc(i.recommendation)}${i.recovery?`<br><small>Sandbox after: ${esc(i.recovery.latency)} ms, ${esc(i.recovery.errors)}% errors</small>`:''}</td><td>${esc(i.mode)}</td><td><span class="status ${esc(i.status)}">${esc(i.status)}</span></td><td>${button}</td></tr>`;
  }).join(''):'<tr><td colspan="5" class="empty">No incidents yet. Start a failure simulation to investigate one.</td></tr>';
  $('quality').innerHTML=['precision','recall','f1'].map(k=>`<article><span>${k.toUpperCase()}</span><strong>${fmt(data.model[k]*100)}</strong></article>`).join('');
  const m=data.model,c=m.confusion_matrix;
  $('model-info').innerHTML=`<span><b>${m.training_samples}</b> train samples</span><span><b>${m.test_samples}</b> held-out samples</span><span>TN <b>${c[0][0]}</b> � FP <b>${c[0][1]}</b> � FN <b>${c[1][0]}</b> � TP <b>${c[1][1]}</b></span>`;
  $('audit-list').innerHTML=data.audit.length?data.audit.map(e=>`<article class="audit-item"><span class="event-dot"></span><div><strong>${esc(e.action.toUpperCase())} � #${e.incident_id}</strong><p>${esc(e.detail)}</p><time>${esc(date(e.time))}</time></div></article>`).join(''):'<div class="empty">No recorded actions.</div>';
  renderChart(data.samples);
  if(data.role==='viewer') for(const id of ['simulate','ingest-logs']) $(id).disabled=true;
  if(data.role==='viewer') for(const form of document.querySelectorAll('#custom-form,#forecast-form,#logs-form')) for(const control of form.querySelectorAll('button,input,textarea')) control.disabled=true;
}
async function refresh(){const overview=await api('/api/overview');render(overview);updateAssistant(overview);await updateInference(overview.role);await refreshProcess(overview.role);await refreshRepair(overview.role,overview.advisor_enabled);const h=await api('/api/model/health');$('model-health').textContent=`Monitoring: ${h.status.replaceAll('_',' ')} (${h.observations} observation samples)${h.shifted_features.length?' | Shifted: '+h.shifted_features.join(', '):''}. ${h.note}`;}
async function perform(button,operation){if(busy)return;setBusy(true);button.disabled=true;try{await operation();await refresh();}catch(e){notice(e.message,true);}finally{setBusy(false);button.disabled=false;}}
$('refresh').addEventListener('click',()=>perform($('refresh'),async()=>notice('Refreshing telemetry and incidents.')));
$('simulate').addEventListener('click',()=>perform($('simulate'),async()=>{const result=await api('/api/simulate',{scenario:$('scenario').value});notice(result.anomaly?`Incident #${result.incident.id} detected. Review and approve recovery below.`:'Sample classified as normal.');}));
$('custom-form').addEventListener('submit',e=>{e.preventDefault();const btn=e.submitter;perform(btn,async()=>{const payload=Object.fromEntries([...new FormData(e.target)].map(([k,v])=>[k,Number(v)]));const result=await api('/api/analyze',payload);notice(result.anomaly?`Anomaly detected: ${result.incident.title}. Observation only.`:'Sample classified as normal.');});});
$('incident-rows').addEventListener('click',e=>{const btn=e.target.closest('button[data-action]');if(!btn)return;perform(btn,async()=>{if(btn.dataset.action==='advice'){const result=await api(`/api/incidents/${btn.dataset.id}/advice`,{});notice(result.advice);return;}if(btn.dataset.action==='plan'){const plan=await api(`/api/incidents/${btn.dataset.id}/plan`);notice(`Plan: ${plan.description} Evidence: ${plan.evidence.detail} Checks: ${plan.checks.join('; ')}.`);return;}const result=await api(`/api/incidents/${btn.dataset.id}/${btn.dataset.action}`,{});notice(btn.dataset.action==='rollback-test'?`Incident #${result.id}: validation failed deliberately; old sandbox state restored.`:`Incident #${result.id}: ${result.status}. No host changes performed.`);});});
refresh().catch(e=>notice(e.message,true));
refreshAdvanced();
setInterval(()=>{if(!busy)refresh().catch(e=>notice(e.message,true));},15000);
const demoWindow = rising => Array.from({length:6},(_,i)=>rising?{cpu:30+7*i,memory:48+3*i,latency:140+95*i,errors:Number((.4+.6*i).toFixed(1))}:{cpu:32,memory:48,latency:135,errors:.4});
const writeWindow = rising => {$('forecast-input').value=JSON.stringify(demoWindow(rising),null,2);};
$('stable').addEventListener('click',()=>writeWindow(false));
$('rising').addEventListener('click',()=>writeWindow(true));
writeWindow(false);
$('forecast-form').addEventListener('submit',e=>{e.preventDefault();perform(e.submitter,async()=>{
  const data=await api('/api/forecast',{samples:JSON.parse($('forecast-input').value)});
  $('forecast-result').innerHTML=`<div class="risk ${esc(data.risk_level)}">${fmt(data.risk_score*100)} ${esc(data.risk_level)} risk</div><p>${esc(data.note)}</p><p>Held-out synthetic F1: <strong>${fmt(data.model.f1*100)}</strong> (${data.model.test_samples} test windows)</p>`+(data.xgboost?'<p>XGBoost: '+esc(data.xgboost.status||fmt(data.xgboost.score*100))+' (advisory)</p>':'');
});});
$('log-example').addEventListener('click',()=>{$('log-input').value=[{service:'gateway',level:'INFO',message:'Request completed',latency_ms:110},{service:'payments',level:'ERROR',message:'Database connection timeout',latency_ms:2100},{service:'payments',level:'ERROR',message:'Upstream timeout',latency_ms:4200},{service:'worker',level:'WARN',message:'Memory limit warning',latency_ms:300}].map(v=>JSON.stringify(v)).join('\n');});
$('logs-form').addEventListener('submit',e=>{e.preventDefault();perform(e.submitter,async()=>{
  const input=$('log-input').value.trim();const entries=input.startsWith('[')?JSON.parse(input):input.split(/\r?\n/).filter(v=>v.trim()).map(v=>JSON.parse(v));
  const data=await api('/api/logs',{entries});
  $('log-result').innerHTML=`<h3>${data.total} logs analyzed</h3>${data.services.map(s=>`<div class="log-row"><strong>${esc(s.service)}</strong><span>${s.errors}/${s.total} errors (${s.error_rate}%) � P95 ${s.p95_latency_ms===null?'N/A':`${s.p95_latency_ms} ms`}</span></div>`).join('')}<h3>Investigation suggestions</h3>${data.patterns.length?`<ul>${data.patterns.map(p=>`<li><strong>${esc(p.type.replaceAll('_',' '))} (${p.count})</strong>: ${esc(p.recommendation)}</li>`).join('')}</ul>`:'<p>No recognized warning patterns.</p>'}`;
});});

const readLogs = ()=>{const input=$('log-input').value.trim();return input.startsWith('[')?JSON.parse(input):input.split(/\r?\n/).filter(v=>v.trim()).map(v=>JSON.parse(v));};
$('ingest-logs').addEventListener('click',()=>perform($('ingest-logs'),async()=>{const result=await api('/api/logs/ingest',{entries:readLogs()});notice(`Saved batch #${result.id}: ${result.summary.total} aggregated records. Raw messages not retained.`);}));
$('recent-batches').addEventListener('click',()=>perform($('recent-batches'),async()=>{const data=await api('/api/logs/batches');$('log-result').innerHTML=data.batches.length?`<h3>Recent log batches</h3>${data.batches.map(b=>`<div class="log-row"><strong>Batch #${b.id} � ${b.summary.total} logs</strong><span>${esc(date(b.received))}</span></div>`).join('')}`:'<p>No batches ingested yet.</p>';}));

async function refreshProcess(role){const p=await api('/api/process-lab');const events=await api('/api/process-lab/events');$('process-state').innerHTML=`<article><span>STATE</span><strong>${esc(p.state)}</strong></article><article><span>PID</span><strong>${p.pid??'-'}</strong></article><article><span>RSS (MiB)</span><strong>${(p.rss_bytes/1048576).toFixed(1)}</strong></article>`;$('process-detail').textContent=`Health probe: ${p.probe_ok?'passed':'not healthy'} | Latency: ${p.probe_latency_ms??'-'} ms | Last PID: ${p.previous_pid??'-'} | Exit code: ${p.exit_code??'-'}`;const allowed={start:['stopped'],crash:['healthy','degraded'],degrade:['healthy'],approve:['failed','degraded'],recover:['approved']};for(const b of $('process-actions').querySelectorAll('button'))b.disabled=role==='viewer'||(b.dataset.process!=='stop'&&!allowed[b.dataset.process].includes(p.state));$('measured-prediction').textContent=p.measured_latency_score===null?'Measured latency classifier: no live sample.':`Measured latency degradation score: ${fmt(p.measured_latency_score*100)}. Trained on measured local fault-injection sessions, not calibrated production probability.`;$('process-events').innerHTML=events.events.slice(0,5).map(e=>`<article class="audit-item"><span class="event-dot"></span><div><strong>${esc(e.action.toUpperCase())} � ${esc(e.payload.state)}</strong><p>PID ${e.payload.pid??'-'} | Probe ${e.payload.probe_ok?'passed':'unhealthy'}</p><time>${esc(date(e.time))}</time></div></article>`).join('');}
$('process-actions').addEventListener('click',async e=>{const b=e.target.closest('button[data-process]');if(!b||busy)return;setBusy(true);b.disabled=true;try{const r=await api(`/api/process-lab/${b.dataset.process}`,{});notice(`Owned process: ${r.state} | PID ${r.pid??'-'}`);await refresh();}catch(error){notice(error.message,true);await refresh().catch(()=>{});}finally{setBusy(false);}});

$('sign-out').addEventListener('click',async()=>{try{await api('/auth/logout',{});window.location.assign(authMode==='web'?'/login':'/auth/signed-out');}catch(e){notice(e.message,true);}});

async function refreshRepair(role,advisorEnabled){const r=await api('/api/code-repair');$('repair-status').textContent=r.state==='idle'?'Select a fixture to generate a tested patch.':`${r.title} | ${r.state} | ${r.proposal_source||'deterministic-ast'} | Baseline: ${r.baseline_tests.passed_count}/${r.baseline_tests.total} | Candidate: ${r.candidate_tests.passed_count}/${r.candidate_tests.total} | Last validation: ${r.last_validation.passed?'passed':'failed; original retained'}`;$('repair-diff').textContent=r.diff||'';const allowed={start:['idle','recovered'],'llm-start':['idle','recovered'],approve:['proposed'],apply:['approved'],'rollback-test':['approved'],reset:['idle','proposed','approved','recovered']};for(const b of $('repair-actions').querySelectorAll('button'))b.disabled=role==='viewer'||(b.dataset.repair==='llm-start'&&!advisorEnabled)||!allowed[b.dataset.repair].includes(r.state);}
$('repair-actions').addEventListener('click',async e=>{const b=e.target.closest('button[data-repair]');if(!b||busy)return;setBusy(true);b.disabled=true;try{const r=await api('/api/code-repair/'+b.dataset.repair,['start','llm-start'].includes(b.dataset.repair)?{scenario:$('repair-scenario').value}:{});notice('Code repair lab: '+r.state);await refresh();}catch(error){notice(error.message,true);await refresh().catch(()=>{});}finally{setBusy(false);}});

async function refreshAdvanced(){try{const r=await api('/api/advanced-models');$('advanced-rows').innerHTML=r.models.map(m=>`<tr><td>${esc(m.model)}</td><td>${esc(m.source)}</td><td>${esc(m.test)}</td><td>${esc(m.f1===undefined?'Accuracy '+m.accuracy:'F1 '+m.f1+' | recall '+m.recall)}</td></tr>`).join('');$('advanced-note').textContent=r.scope;}catch(e){$('advanced-note').textContent=e.message;}}

function updateAssistant(o){$('assistant-status').textContent=o.advisor_enabled?'Local LLM configured':'Local LLM off';$('assistant-submit').disabled=!o.advisor_enabled||o.role==='viewer';}
$('assistant-form').addEventListener('submit',async e=>{e.preventDefault();const b=$('assistant-submit');if(b.disabled||busy)return;const topic=$('assistant-topic').value;const payload={topic};if(topic==='incident')payload.incident_id=Number($('assistant-incident').value);setBusy(true);b.disabled=true;$('assistant-result').textContent='Analyzing with local model...';try{const r=await api('/api/assistant',payload);$('assistant-result').textContent=r.advice+'\n\nAdvisory only - validate before acting.';}catch(err){$('assistant-result').textContent=err.message;}finally{setBusy(false);b.disabled=false;}});

async function updateInference(role){const r=await api('/api/advanced-inference/status');$('inference-submit').disabled=!r.enabled||role==='viewer';}
$('inference-example').addEventListener('click',async()=>{try{const r=await api('/api/advanced-inference/'+$('inference-kind').value+'/example');$('inference-input').value=JSON.stringify(r.features,null,2);}catch(e){notice(e.message,true);}});
$('inference-form').addEventListener('submit',async e=>{e.preventDefault();const b=$('inference-submit');if(b.disabled||busy)return;setBusy(true);b.disabled=true;try{const r=await api('/api/advanced-inference/'+$('inference-kind').value,{features:JSON.parse($('inference-input').value)});$('inference-result').textContent=JSON.stringify(r,null,2);}catch(err){$('inference-result').textContent=err.message;}finally{setBusy(false);b.disabled=false;}});

