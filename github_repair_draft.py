"""Prepare a sanitized draft PR for an existing, authorized repair branch."""
import argparse
import json
from pathlib import Path
import re
import subprocess

REPO=re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')
BRANCH=re.compile(r'[A-Za-z0-9][A-Za-z0-9_./-]{0,199}')
def command(repo,head,base):
    if not REPO.fullmatch(repo) or not BRANCH.fullmatch(head) or not BRANCH.fullmatch(base) or head==base or any(x in branch for branch in (head,base) for x in ('..','//','@{')):raise ValueError('Use an owned owner/repo and separate existing branch names.')
    return ['gh','pr','create','--repo',repo,'--head',head,'--base',base,'--draft','--title','AutoHeal: proposed repair for review','--body-file','-']

def body(report):
    verified=report.get('postmortem',{}).get('verified_resolution') is True
    return '## Proposed repair\nReview the existing branch changes and attach reproducible tests.\n\n- Isolated resolution: '+('recorded (not external production validation)' if verified else 'not verified')+'\n- Confirm target and scope, run regression tests, and obtain human approval.\n- Confirm rollback and monitoring before deployment.\n\nNo private telemetry, incident identifiers or logs included. This draft does not authorize merge, deploy or recovery.\n'

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',required=True);p.add_argument('--head',required=True);p.add_argument('--base',required=True);p.add_argument('--report',type=Path,required=True);p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if a.report.stat().st_size>1024*1024:p.error('Report exceeds 1 MiB.')
    text=body(json.loads(a.report.read_text(encoding='utf-8')));argv=command(a.repo,a.head,a.base)
    if a.execute:subprocess.run(argv,input=text,text=True,check=True,timeout=60)
    else:print('Preview only. No GitHub changes until --execute is supplied.\n'+text)
if __name__=='__main__':main()
