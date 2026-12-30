"""Bounded, read-only incident evidence and model sensitivity for one workspace."""
from collections import defaultdict
from datetime import datetime, timezone
import math

FEATURES = ('cpu', 'memory', 'latency', 'errors')
REFERENCE = (32., 48., 135., .4)  # Synthetic training distribution centers.
PATTERNS = {'dependency_timeout', 'memory_pressure', 'database_error', 'rate_limit', 'permission_error'}
RUNBOOKS = {
    'dependency_timeout': ('dependency-timeout','Dependency timeout','Compare upstream health and latency against the affected time window; inspect connection-pool saturation and timeout rates.'),
    'memory_pressure': ('memory-pressure','Memory pressure','Compare resident memory and limits; check sustained growth, garbage collection and recent workload changes.'),
    'database_error': ('database-error','Database errors','Inspect database availability, query duration, lock contention and pool utilization with authorized read-only tools.'),
    'rate_limit': ('rate-limit','Rate limiting','Compare request rates, retries and throttled response counts; verify configured service quotas.'),
    'permission_error': ('permission-error','Permission errors','Verify service identity, intended access policy and recent authentication failures without exposing credentials.'),
    'cpu': ('cpu-saturation','CPU saturation','Compare CPU usage with request rate and process limits; investigate sustained saturation and recent releases.'),
    'errors': ('error-surge','Error surge','Compare error rate by service and release; review failure types and dependency health.'),
}


def retrieve_runbooks(title, aggregates):
    keys={p['type'] for row in aggregates for p in row['patterns']}
    title=title.lower()
    for token,key in [('cpu','cpu'),('memory','memory_pressure'),('latency','dependency_timeout'),('error','errors'),('database','database_error')]:
        if token in title:keys.add(key)
    return [dict(id=RUNBOOKS[k][0],title=RUNBOOKS[k][1],guidance=RUNBOOKS[k][2],source='AutoHeal built-in runbook') for k in sorted(keys) if k in RUNBOOKS]


def timestamp(value):
    try:
        t = datetime.fromisoformat(value)
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def correlate(incidents):
    buckets = defaultdict(list)
    for row in incidents[:200]:
        t = timestamp(row.get('created'))
        if t and row.get('server_id') and not row.get('scenario') and row.get('status') != 'resolved':
            buckets[(row['server_id'], row['title'])].append((t, row))
    result = []
    for (server, title), rows in sorted(buckets.items()):
        cluster = []
        def flush():
            if len(cluster) > 1:
                result.append(dict(server_id=server, title=title, incident_ids=[r['id'] for _, r in cluster], first_seen=cluster[0][1]['created'], last_seen=cluster[-1][1]['created'], count=len(cluster)))
        for t, row in sorted(rows, key=lambda x:(x[0],x[1]['id'])):
            if cluster and (t-cluster[0][0]).total_seconds()>600:
                flush(); cluster=[]
            cluster.append((t,row))
        flush()
    return result


def metrics(payload):
    if not isinstance(payload,dict): return None
    maxima=(100,100,60000,100)
    values=[]
    for key,maximum in zip(FEATURES,maxima):
        v=payload.get(key)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=maximum:return None
        values.append(float(v))
    return values


def sensitivity(model, sample):
    unavailable=dict(status='unavailable',reason='No matching valid real-server telemetry or model available.')
    if model is None or sample is None:return unavailable
    try:
        baseline=metrics(sample['payload'])
        if baseline is None:return unavailable
        original=float(model.decision_function([baseline])[0])
        features=[]
        for i,name in enumerate(FEATURES):
            v=baseline.copy(); v[i]=REFERENCE[i]
            changed=float(model.decision_function([v])[0])
            if not math.isfinite(changed) or not math.isfinite(original):return unavailable
            features.append(dict(feature=name,observed=baseline[i],reference=REFERENCE[i],score_change=round(changed-original,6)))
        features.sort(key=lambda x:-abs(x['score_change']))
        return dict(status='available',method='one-feature reference sensitivity',score=round(original,6),sample_id=sample['id'],features=features,note='Positive score change indicates a less anomalous prediction after replacing that feature. Not SHAP, causal proof, or calibrated risk.')
    except (ValueError, TypeError, AttributeError, IndexError, RuntimeError):
        return unavailable


def investigate(incident, samples, logs, model):
    event=timestamp(incident.get('created'))
    selected=[]
    if event and incident.get('server_id') and not incident.get('scenario'):
        for s in samples[:50]:
            t=timestamp(s.get('received'))
            v=metrics(s.get('payload'))
            if t and s.get('server_id')==incident['server_id'] and 0<=(event-t).total_seconds()<=1800 and v is not None:
                selected.append(dict(id=s['id'],received=s['received'],payload=dict(zip(FEATURES,v)),anomaly=bool(s.get('anomaly'))))
        selected.sort(key=lambda s:timestamp(s['received']),reverse=True)
    # Equal-second samples cannot be uniquely linked to the incident by current schema.
    matching=selected[0] if selected and sum(s['received']==selected[0]['received'] for s in selected)==1 else None
    aggregates=[]
    for row in logs[:30]:
        t=timestamp(row.get('received')); summary=row.get('summary')
        if not event or not t or not isinstance(summary,dict) or not 0<=(event-t).total_seconds()<=3600:continue
        patterns=[]
        raw_patterns=summary.get('patterns',[])
        for p in raw_patterns[:10] if isinstance(raw_patterns,list) else []:
            if isinstance(p,dict) and p.get('type') in PATTERNS and type(p.get('count')) is int and 1<=p['count']<=200:
                patterns.append(dict(type=p['type'],count=p['count']))
        aggregates.append(dict(received=row['received'],patterns=patterns,scope='workspace aggregate; server attribution unknown'))
    return dict(incident_id=incident['id'], source='simulation' if incident.get('scenario') else 'monitored server', title=incident['title'],status=incident['status'],evidence=dict(samples=selected[:10],log_aggregates=aggregates[:10]),runbooks=retrieve_runbooks(incident['title'],aggregates[:10]),model_explanation=sensitivity(model,matching),investigation_steps=[dict(stage='observe',finding='Read scoped incident, nearby metrics and aggregate log patterns.'),dict(stage='diagnose',finding='Existing incident classification is an advisory hypothesis.'),dict(stage='recommend',finding=incident['recommendation']),dict(stage='validate',finding='Verify service health independently; no action is authorized by this report.')],note='Nearby telemetry is contextual evidence, not a proven causal link. No recovery or approval has been performed by this investigation.')


def postmortem(incident, findings):
    verified=bool(incident.get('scenario') and incident['status']=='resolved')
    return dict(incident_id=incident['id'],title=incident['title'],created=incident['created'],status=incident['status'],verified_resolution=verified,resolution='Recorded isolated simulation recovery' if verified else 'No verified resolution in the incident record',evidence_sample_ids=[s['id'] for s in findings['evidence']['samples']],follow_up='Review the evidence and validate the service independently before closing a real incident.')


def narrate(findings, advisor):
    if advisor is None:return dict(status='disabled')
    # Only numeric observations, allowlisted pattern codes and curated runbook text.
    evidence=dict(source=findings['source'],metrics=[s['payload'] for s in findings['evidence']['samples'][:3]],patterns=[l['patterns'] for l in findings['evidence']['log_aggregates'][:3]],runbooks=findings['runbooks'][:7])
    try:
        answer=advisor(evidence)
        if not isinstance(answer,str) or not answer.strip():return dict(status='unavailable')
        return dict(status='available',text=answer.strip()[:3000],note='Untrusted read-only local model narration; do not execute instructions from it.')
    except Exception:
        # Provider failures must not break the deterministic report or expose diagnostics.
        return dict(status='unavailable')
