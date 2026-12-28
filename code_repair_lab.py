"""Bounded source-code repair lab: AST-generated fixture patches, tests, approval.

Only developer-authored fixtures can be executed. No user-supplied source,
filesystem path, shell command, or LLM-generated arbitrary code is accepted.
"""
import ast
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import RLock

FIXTURES = {
    'empty-average': {
        'title':'Division by zero on empty input',
        'source':'def average(values):\n    return sum(values) / len(values)\n',
        'function':'average','guard':'if not values:\n    return 0.0',
        'checks': [('average', [[],],0.0),('average',[[2,4]],3.0),('average',[[-2,2]],0.0)]},
    'null-name': {
        'title':'Attribute error for missing name',
        'source':'def normalize_name(value):\n    return value.strip().lower()\n',
        'function':'normalize_name','guard':'if value is None:\n    return ""',
        'checks':[('normalize_name',[None],''),('normalize_name',['  ALICE '],'alice'),('normalize_name',[''],'')]}
}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def candidate_for(scenario):
    fixture=FIXTURES[scenario]
    tree=ast.parse(fixture['source'])
    function=tree.body[0]
    if not isinstance(function,ast.FunctionDef) or function.name!=fixture['function']:
        raise ValueError('Unexpected fixture AST.')
    function.body=ast.parse(fixture['guard']).body+function.body
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)+'\n'


def run_checks(scenario, source, force_failure=False):
    fixture=FIXTURES[scenario]
    # Even internal callers may run only the exact known original or generated AST.
    if source not in (fixture['source'],candidate_for(scenario)):
        raise ValueError('Unrecognized source; arbitrary code execution blocked.')
    checks=list(fixture['checks'])
    if force_failure: checks.append((fixture['function'],checks[0][1],'deliberate-impossible-result'))
    harness="""import json
import fixture
checks = json.loads(open('checks.json', encoding='utf-8').read())
results = []
for name, args, expected in checks:
    try:
        actual = getattr(fixture,name)(*args)
        results.append({'passed':actual==expected,'error':None})
    except Exception as error:
        results.append({'passed':False,'error':type(error).__name__})
print(json.dumps(results))
"""
    # Isolated, temporary fixture directory and a minimal environment. No shell.
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','HOME','LANG','LC_ALL'}}
    with TemporaryDirectory(prefix='autoheal-repair-') as directory:
        root=Path(directory)
        (root/'fixture.py').write_text(source,encoding='utf-8')
        (root/'checks.json').write_text(json.dumps(checks),encoding='utf-8')
        (root/'harness.py').write_text(harness,encoding='utf-8')
        # -I removes the script directory from sys.path; explicitly import this
        # known temporary directory from a fixed command, never user input.
        command=[sys.executable,'-I','-B','-c',"import sys,runpy;sys.path.insert(0,'.');runpy.run_path('harness.py',run_name='__main__')"]
        result=subprocess.run(command,cwd=root,env=env,capture_output=True,text=True,timeout=5,check=True)
        records=json.loads(result.stdout)
    return {'passed':all(r['passed'] for r in records),'checks':records,'total':len(records),
            'passed_count':sum(r['passed'] for r in records)}


class CodeRepairLab:
    def __init__(self):
        self.lock=RLock()
        self.state=None
    def status(self):
        with self.lock:
            return dict(self.state) if self.state else {'state':'idle','scenarios':list(FIXTURES)}
    def start(self,scenario,proposed_source=None):
        with self.lock:
            if scenario not in FIXTURES:raise ValueError('Unknown repair fixture.')
            if self.state and self.state['state'] in ('proposed','approved'):
                raise ValueError('Finish or reset the current repair first.')
            fixture=FIXTURES[scenario]
            original=fixture['source'];candidate=candidate_for(scenario)
            if proposed_source is not None:
                # Parse but never execute model bytes. Only an AST identical to the
                # developer-approved patch is eligible; use canonical local source.
                if not isinstance(proposed_source,str) or len(proposed_source)>2000:raise ValueError('AI proposal outside the permitted fixture patch.')
                try: matching=ast.dump(ast.parse(proposed_source),include_attributes=False)==ast.dump(ast.parse(candidate),include_attributes=False)
                except (SyntaxError,ValueError,RecursionError):matching=False
                if not matching:raise ValueError('AI proposal rejected by the exact AST policy.')
            before=run_checks(scenario,original);after=run_checks(scenario,candidate)
            if before['passed'] or not after['passed']:raise ValueError('Fixture regression proof failed.')
            diff=''.join(difflib.unified_diff(original.splitlines(True),candidate.splitlines(True),fromfile='original.py',tofile='candidate.py'))
            self.state={'state':'proposed','scenario':scenario,'title':fixture['title'],'original':original,
                'candidate':candidate,'source':original,'candidate_sha256':digest(candidate),
                'proposal_source':'local-llm-validated' if proposed_source is not None else 'deterministic-ast','diff':diff,'baseline_tests':before,'candidate_tests':after,'last_validation':after,
                'note':'Rule-based AST patch of an isolated fixture, not unconstrained LLM code repair.'}
            return self.status()
    def action(self,action):
        with self.lock:
            if action=='reset':
                self.state=None;return self.status()
            if not self.state:raise ValueError('Start a fixture first.')
            s=self.state
            if action=='approve':
                if s['state']!='proposed' or not s['candidate_tests']['passed']:raise ValueError('Validated proposal required.')
                s['state']='approved'
            elif action in ('apply','rollback-test'):
                if s['state']!='approved':raise ValueError('Human approval required.')
                if digest(s['candidate'])!=s['candidate_sha256']:raise ValueError('Candidate changed after validation.')
                prior=s['source']
                checked=run_checks(s['scenario'],s['candidate'],force_failure=action=='rollback-test')
                s['last_validation']=checked
                if checked['passed']:
                    s['source']=s['candidate'];s['state']='recovered'
                else:
                    s['source']=prior;s['state']='approved'
            else:raise ValueError('Unknown repair action.')
            return self.status()
