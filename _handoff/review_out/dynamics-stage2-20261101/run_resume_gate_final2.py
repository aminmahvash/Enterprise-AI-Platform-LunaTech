"""Audit-only runner: extract original 14 names, add reviewed security targets."""
import hashlib,json,pathlib,subprocess
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/'resume-final2-gate';out.mkdir(exist_ok=True)
files=[v['file'] for v in json.loads((base/'release-gate/target-results.json').read_text())]
assert len(files)==14 and len(set(files))==14
files+=['test_stage2_security.py','test_stage2_http_quota.py','test_owner_general_chat.py']
def source_hashes():
    paths=list((root/'backend/app').rglob('*.py'))+list((root/'backend').glob('test*.py'))
    paths+=list((root/'backend/app/sql_agent').glob('*.json'))
    paths+=[root/p for p in ('backend/app/schema_catalog.json','backend/run_owner_pilot.py','launcher.bat','start_local.bat','backend/offline_sql_fixture.py','test_golden_offline.py')]
    return {str(p.relative_to(root)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
before=source_hashes();head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
stamp=dict(head=head,start_utc=datetime.now(timezone.utc).isoformat(),source_hashes=before,
           bootstrap_sha256=hashlib.sha256((base/'offline_bootstrap_agent_enabled.py').read_bytes()).hexdigest())
(out/'stamp.json').write_text(json.dumps(stamp,indent=2))
rows=[]
for file in files:
    dest=out/pathlib.Path(file).stem;dest.mkdir(exist_ok=True)
    argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root),'backend/'+file,str(dest)]
    with (dest/'output.log').open('wb') as log:
        result=subprocess.run(argv,cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=150)
    rows.append(dict(file=file,exit=result.returncode,argv=argv,cwd=str(root)))
    (out/'target-results.json').write_text(json.dumps(rows,indent=2));print(file,result.returncode,flush=True)
stamp.update(end_utc=datetime.now(timezone.utc).isoformat(),source_unchanged=before==source_hashes())
(out/'stamp.json').write_text(json.dumps(stamp,indent=2))
raise SystemExit(0 if stamp['source_unchanged'] and all(r['exit']==0 for r in rows) else 1)

