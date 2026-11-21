import subprocess,pathlib,json,hashlib,csv,re
from datetime import datetime,timezone
r=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
get=lambda *a:subprocess.check_output(['git',*a],cwd=r).decode('utf-8').strip()
state=dict(checked_at=datetime.now(timezone.utc).isoformat(),head=get('rev-parse','HEAD'),branch=get('branch','--show-current'),status=get('status','--porcelain=v1'),worktrees=get('worktree','list','--porcelain'),baseline_status=subprocess.check_output(['git','-C',str(r.parent/'lunatech_baseline'),'status','--porcelain=v1']).decode(),untracked=get('ls-files','--others','--exclude-standard').splitlines())
paths=['backend/app/schema_catalog.json','backend/app/services/chat_service.py','backend/app/services/crm_vocabulary.py','backend/app/services/incident_sql.py','backend/app/services/question_router.py','backend/app/services/filter_coverage.py','backend/app/sql_agent/executor.py','backend/app/sql_agent/semantic_catalog.py','backend/app/sql_agent/owner_session.py','backend/run_owner_pilot.py','launcher.bat','start_local.bat','backend/test_golden_offline.py','test_golden_offline.py','docs/PHASE3_STATUS.md','docs/DECISIONS.md','docs/AGENT_HANDOFF.md']
state['tracked_files_match_head']={p:(r/p).read_bytes()==subprocess.check_output(['git','show','HEAD:'+p],cwd=r) for p in paths}
# Git may normalize CRLF; hash the working bytes separately and compare Git's worktree hash.
state['worktree_git_diff_empty']=not get('diff','--name-only') and not get('diff','--cached','--name-only')
state['file_hashes']={p:hashlib.sha256((r/p).read_bytes()).hexdigest() for p in paths}
(out/'repo-state.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
a=json.loads((out/'changed-file-inventory.json').read_text(encoding='utf-8'))
external=pathlib.Path(r'C:\Users\Administrator\.gemini\antigravity\brain\e9f2b8fd-b6ea-4e0c-8b3d-5b75f4639edf')
rows=[]
for x in a:
 p=x['path'];group='artifact' if p.startswith('artifacts/') else x['group']
 rows.append(dict(path=p,tracked='yes',present_at_HEAD='yes',changed_in_497a82f=x['commits'].get('497a82f','no'),changed_in_6d8af70=x['commits'].get('6d8af70','no'),kind=group,credential_or_token='no token-shaped literal found in limited text scan; not a secret-free guarantee',customer_data='unverified; synthetic/metadata field markers' if x['flags'] else 'not established by scan',recommendation='retain; detailed source findings in review report' if group not in ('artifact','temporary_or_misc') else 'archive/quarantine after owner decision; do not delete in Stage 1'))
for p in state['untracked']:
 rows.append(dict(path=p,tracked='untracked; name only',present_at_HEAD='no',changed_in_497a82f='no',changed_in_6d8af70='no',kind='scratch script',credential_or_token='NOT INSPECTED per user rule',customer_data='NOT INSPECTED per user rule',recommendation='no execution or deletion; owner review'))
for p in external.rglob('*'):
 if p.is_file():rows.append(dict(path=str(p),tracked='outside repository',present_at_HEAD='no',changed_in_497a82f='no',changed_in_6d8af70='no',kind='external report' if p.name.endswith('.md') else 'external scratch/artifact',credential_or_token='not inspected (except catalog report)',customer_data='unverified; do not export',recommendation='retain privately; move only reviewed catalog report to docs after Stage 2 approval'))
with (out/'temporary-artifact-inventory.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
print('STATE',json.dumps({k:v for k,v in state.items() if k not in ('file_hashes','worktrees','tracked_files_match_head')}))
print('inventory_rows',len(rows),'tracked',len(a),'untracked',len(state['untracked']),'external',len(rows)-len(a)-len(state['untracked']))
