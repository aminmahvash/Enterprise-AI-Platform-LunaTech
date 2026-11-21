"""Traceable test evidence composition; no application imports or live I/O.

Fourteen unchanged targets from the full gate plus the rerun two-method
selected-provider target. Only its fixture changed; no other target imports it.
Every application and selected target digest must match current disk.
"""
import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=OUT/'worktree'
paths=[OUT/'final-context-gate/evidence.json',OUT/'selected-fixture-final/evidence.json']
parts=[json.loads(p.read_text(encoding='utf-8')) for p in paths]
assert all(p['source_unchanged'] for p in parts)
records=[r for r in parts[0]['results'] if r['file']!='test_owner_selected_provider.py']+parts[1]['results']
assert {r['file'] for r in records}=={r['file'] for r in parts[0]['results']} and len(records)==15
assert all(r['exit']==0 and r['guard'] and not r['guard']['denied'] and not r['guard']['failures'] and not r['guard']['errors'] for r in records)
hashes={}
for i,part in enumerate(parts):
 for name,digest in part['source_hashes'].items():
  if i==0 and Path(name).as_posix()=='backend/test_owner_selected_provider.py':continue
  assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,('SOURCE_CHANGED',name)
  assert name not in hashes or hashes[name]==digest
  hashes[name]=digest
dest=OUT/'final-composed-gate';dest.mkdir(exist_ok=False)
doc=dict(utc=datetime.now(timezone.utc).isoformat(),source_unchanged=True,source_hashes=hashes,results=records,
 composition=[dict(path=str(p.relative_to(OUT)),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths],
 explanation='14 unchanged full-gate targets + selected-provider rerun after fixture-only entity-default correction; no product SQL/assertion change')
(dest/'evidence.json').write_text(json.dumps(doc,indent=2),encoding='utf-8')
print(json.dumps(dict(files=len(records),methods=sum(r['guard']['tests'] for r in records),all_pass=True,current_source_match=True)))
