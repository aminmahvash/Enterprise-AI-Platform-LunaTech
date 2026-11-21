"""Targeted MVP gates using the existing no-secret/no-network bootstrap."""
import hashlib,json,pathlib,subprocess,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent/sys.argv[1]
out.mkdir(exist_ok=False)
bootstrap=root.parent/'review_out/dynamics-stage2-20261101/offline_bootstrap_agent_enabled.py'
files=['test_mvp_catalog.py','test_stage2_security.py','test_semantic_catalog_admin.py','test_stage2_http_quota.py',
       'test_stage2_owner_tools.py','test_shared_conversational_agent.py','test_owner_live_repairs.py',
       'test_golden_questions_contract.py','test_stage2_auth.py']
if len(sys.argv)>2:files=sys.argv[2:]
paths=list((root/'backend/app').rglob('*.py'))+[root/'backend/app/schema_catalog.json',root/'backend/app/sql_agent/incident_semantic_catalog.v1.json']
paths += [root/'backend'/name for name in files]
paths += [root/'backend/run_owner_pilot.py']
hashes={str(p.relative_to(root)) if p.is_relative_to(root) else str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
results=[]
for name in files:
 dest=out/pathlib.Path(name).stem;dest.mkdir()
 target=name if pathlib.Path(name).is_absolute() else 'backend/'+name
 argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(bootstrap),str(root),target,str(dest)]
 with (dest/'output.log').open('wb') as handle:r=subprocess.run(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT,timeout=120)
 log=(dest/'output.log').read_text(encoding='utf-8')
 records=[json.loads(line.split(' ',1)[1]) for line in log.splitlines() if line.startswith('REVIEW_GUARD_RESULT ')]
 results.append(dict(file=name,exit=r.returncode,guard=records[-1] if records else None,argv=argv))
 (out/'results.json').write_text(json.dumps(results,indent=2));print(name,r.returncode,flush=True)
unchanged=all(hashlib.sha256((root/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
result=dict(checked_utc=datetime.now(timezone.utc).isoformat(),interpreter=sys.version,source_hashes=hashes,
            source_unchanged=unchanged,results=results)
(out/'evidence.json').write_text(json.dumps(result,indent=2))
raise SystemExit(0 if unchanged and all(r['exit']==0 and r['guard'] and not r['guard']['denied'] for r in results) else 1)
