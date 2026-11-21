"""Only changed external entrypoint/orchestration; preserve prior product gate."""
import hashlib,json,pathlib,subprocess
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');base=pathlib.Path(__file__).resolve().parent
out=base/'smoke-affected-20261102-final';out.mkdir(exist_ok=True)
prior=json.loads((base/'resume-final3-gate/stamp.json').read_text())
assert prior['source_unchanged']
before=dict(prior['source_hashes'])
assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in before.items())
for path in (root/'docs/DECISIONS.md',base/'owner_stage2_live_acceptance.py',base/'test_live_acceptance_plan.py',base/'test_smoke_entrypoint.py'):
    before[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
teststamp=dict(source_unchanged=True,source_hashes=before)
results=[]
for file in ('test_smoke_entrypoint.py','test_live_acceptance_plan.py'):
    dest=out/pathlib.Path(file).stem;dest.mkdir(exist_ok=True)
    (dest/'test-stamp.json').write_text(json.dumps(teststamp))
    argv=[str(root/'backend/.venv/Scripts/python.exe'),'-I','-S','-B',str(base/'offline_bootstrap_agent_enabled.py'),str(root),str(base/file),str(dest)]
    with (dest/'output.log').open('wb') as handle:
        result=subprocess.run(argv,cwd=root,stdout=handle,stderr=subprocess.STDOUT,timeout=90)
    results.append(dict(file=file,exit=result.returncode,argv=argv,cwd=str(root)))
    (out/'results.json').write_text(json.dumps(results,indent=2));print(file,result.returncode,flush=True)
unchanged=all(hashlib.sha256((root/name).read_bytes()).hexdigest()==sha for name,sha in before.items())
summary=dict(checked_utc=datetime.now(timezone.utc).isoformat(),prior_gate='resume-final3-gate',
    prior_product_sources_unchanged=True,source_unchanged=unchanged,source_hashes=before,
    bootstrap_sha256=hashlib.sha256((base/'offline_bootstrap_agent_enabled.py').read_bytes()).hexdigest(),results=results)
(out/'evidence.json').write_text(json.dumps(summary,indent=2))
raise SystemExit(0 if unchanged and all(r['exit']==0 for r in results) else 1)


