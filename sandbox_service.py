"""Isolated, deterministic application service and allowlisted repair plans.

The lab executes a bounded example request against per-incident state. It does
not issue operating-system commands or modify any real application.
"""
HEALTHY = {'worker_enabled':True,'capacity':32,'dependency_available':True,'route_valid':True}
FAULTS = {
    'cpu':('worker_enabled',False,'enable_worker','Enable the paused sandbox worker.'),
    'memory':('capacity',0,'restore_capacity','Restore the sandbox queue capacity.'),
    'latency':('dependency_available',False,'restore_dependency','Restore the sandbox dependency.'),
    'errors':('route_valid',False,'restore_route','Restore the sandbox route configuration.'),
}

def initial_state(scenario):
    key,value,_,_=FAULTS[scenario]
    return {**HEALTHY,key:value}

def probe(state):
    """Execute a bounded mock-order request, fail on the active fault."""
    if not state['worker_enabled']: return {'healthy':False,'code':503,'detail':'Worker is paused.'}
    if state['capacity']<1: return {'healthy':False,'code':503,'detail':'Queue cannot accept work.'}
    if not state['dependency_available']: return {'healthy':False,'code':503,'detail':'Dependency unavailable.'}
    if not state['route_valid']: return {'healthy':False,'code':503,'detail':'Route configuration invalid.'}
    return {'healthy':True,'code':200,'detail':'Mock order accepted; bounded service probe passed.'}

def repair_plan(scenario,state):
    key,_,action,description=FAULTS[scenario]
    return {'action':action,'description':description,'patch':{key:HEALTHY[key]},'evidence':probe(state),'requires_approval':True,'checks':['Snapshot previous state','Apply one allowlisted state change','Run the mock-order probe','Rollback on failed probe'],'mode':'isolated_service_lab'}

def execute_plan(scenario,state,force_failed_validation=False):
    plan=repair_plan(scenario,state)
    candidate={**state,**plan['patch']}
    if force_failed_validation: candidate['route_valid']=False; candidate['worker_enabled']=False
    outcome=probe(candidate)
    return (candidate if outcome['healthy'] else state),outcome
