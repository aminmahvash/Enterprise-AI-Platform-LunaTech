"""Local source/evidence/status attestation only; no SQL, model, or lifecycle action."""
import sys,json,hashlib,logging,subprocess
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=Path(r'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree');CANON=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
cfg=r.load_config();e.check_continuous(cfg);assert cfg['scope_hash']==e.authorization_fingerprint()
state=e.registered_budget(cfg).inspect()
def version(root):return subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()
def runtime(port,root):
 value=control(port)
 if not value:return dict(ready=False,version_verified=False)
 manifest=json.loads((r.config_path().parent/'builds'/(value['build_id']+'.json')).read_text(encoding='utf-8'))
 mismatches=[name for name,digest in manifest['backend_sources'].items() if hashlib.sha256((root/name).read_bytes()).hexdigest()!=digest]
 return dict(value,git_head_at_start=manifest['git_head'],disk_sources_match_startup=not mismatches,source_mismatches=mismatches)
gate=json.loads((Path(r'C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/owner-stabilization-final-gate/evidence.json')).read_text(encoding='utf-8'))
gate_matches=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in gate['source_hashes'].items())
doc=dict(utc=datetime.now(timezone.utc).isoformat(),isolated_head=version(ROOT),canonical_head=version(CANON),isolated=runtime(18004,ROOT),canonical=runtime(18001,CANON),
 authorization_mode=cfg['mode'],authorization_enabled=cfg['enabled'],scope_hash=cfg['scope_hash'],scope_unchanged=True,cloud_policy=cfg['cloud_policy'],
 sources=sorted(e.restricted_snapshot().sources),ledger=dict(automatic=state['automatic'],categories=state['attempts'],failed_native_subset=len(state['failed_ids'])),offline_gate_source_match=gate_matches,offline_methods=sum(x['guard']['tests'] for x in gate['results']),
 offline_all_pass=all(x['exit']==0 and not x['guard']['denied'] and x['guard']['failures']==0 and x['guard']['errors']==0 for x in gate['results']),sql_sent=0,provider_calls=0)
(OUT/('attestation-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json')).write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:doc[k] for k in ('utc','isolated_head','canonical_head','offline_gate_source_match','offline_methods','offline_all_pass','scope_unchanged','ledger','sql_sent','provider_calls')}))
