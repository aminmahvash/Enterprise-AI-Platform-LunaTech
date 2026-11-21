"""Affected gates only, existing isolated Python 3.12 bootstrap, no live I/O."""
import hashlib,json,pathlib,subprocess,sys
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/('smoke-resume-affected-'+sys.argv[1]);out.mkdir(exist_ok=False)
prior=json.loads((base/'resume-final3-gate/stamp.json').read_text())
changed={'backend/app/sql_agent/conversational_agent.py','backend/test_stage2_owner_tools.py'}
before={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in prior['source_hashes']}
actual={name for name,sha in before.items() if sha!=prior['source_hashes'][name]}
assert actual==changed,actual
files=[] if len(sys.argv)>2 and sys.argv[2]=='external-only' else [
    'backend/test_shared_conversational_agent.py','backend/test_stage2_owner_tools.py','backend/test_owner_live_repairs.py']
if len(sys.argv)>2:
    files += [str(base/name) for name in ('test_smoke_entrypoint.py','test_live_acceptance_plan.py','test_resume_acceptance.py')]
for path in [root/'docs/DECISIONS.md',base/'owner_stage2_live_acceptance.py',base/'owner_stage2_resume_smoke.py',
             base/'test_live_acceptance_plan.py',base/'test_smoke_entrypoint.py',base/'test_resume_acceptance.py']:
    if path.exists():before[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
results=[]
for file in files:
    dest=out/pathlib.Path(file).stem;dest.mkdir()
    (dest/'test-stamp.json').write_text(json.dumps(dict(source_unchanged=True,source_hashes=before)))
    argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root),file,str(dest)]
    with (dest/'output.log').open('wb') as handle:
        completed=subprocess.run(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT,timeout=120)
    results.append(dict(file=file,exit=completed.returncode,argv=argv))
    print(pathlib.Path(file).name,completed.returncode,flush=True)
    (out/'results.json').write_text(json.dumps(results,indent=2))
unchanged=all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in before.items())
evidence=dict(checked_utc=datetime.now(timezone.utc).isoformat(),interpreter=sys.version,prior_gate='resume-final3-gate',
    changed_product_paths=sorted(changed),remaining_prior_sources_unchanged=True,source_unchanged=unchanged,
    source_hashes=before,results=results,bootstrap_sha256=hashlib.sha256((base/'offline_bootstrap_agent_enabled.py').read_bytes()).hexdigest())
(out/'evidence.json').write_text(json.dumps(evidence,indent=2))
raise SystemExit(0 if unchanged and all(r['exit']==0 for r in results) else 1)
