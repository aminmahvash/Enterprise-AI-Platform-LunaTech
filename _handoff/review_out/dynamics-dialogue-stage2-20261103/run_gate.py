"""Isolated checkout; existing fail-closed no-secret/no-network bootstrap."""
import hashlib,json,subprocess,sys
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=OUT/'worktree'
dest=OUT/sys.argv[1];dest.mkdir(exist_ok=False)
python=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe')
bootstrap=OUT.parent/'dynamics-stage2-20261101/offline_bootstrap_agent_enabled.py'
files=sys.argv[2:];paths=list((ROOT/'backend/app').rglob('*.py'))+[ROOT/'backend/app/schema_catalog.json',ROOT/'backend/run_owner_pilot.py',*[ROOT/'backend'/f for f in files]]
hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths};records=[]
for name in files:
 folder=dest/Path(name).stem;folder.mkdir()
 argv=[str(python),'-I','-S','-B',str(bootstrap),str(ROOT),'backend/'+name,str(folder)]
 with (folder/'output.log').open('wb') as handle:r=subprocess.run(argv,cwd=ROOT,stdout=handle,stderr=subprocess.STDOUT,timeout=150)
 results=[json.loads(line.split(' ',1)[1]) for line in (folder/'output.log').read_text(encoding='utf-8').splitlines() if line.startswith('REVIEW_GUARD_RESULT ')]
 records.append(dict(file=name,exit=r.returncode,guard=results[-1] if results else None,argv=argv));print(name,r.returncode,flush=True)
 (dest/'results.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
same=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
(dest/'evidence.json').write_text(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),source_hashes=hashes,source_unchanged=same,results=records),indent=2),encoding='utf-8')
raise SystemExit(0 if same and all(r['exit']==0 and r['guard'] and not r['guard']['denied'] for r in records) else 1)
