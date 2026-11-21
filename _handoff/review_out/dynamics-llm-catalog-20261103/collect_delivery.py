"""Read-only collection of local final state; no SQL/provider connection."""
import json,sys,logging,hashlib,subprocess
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
from app.sql_agent.sql_budget import BudgetStore
cfg=r.load_config();e.check_continuous(cfg);state=e.registered_budget(cfg).inspect();status=control(18001)
assert status and status['ready'] and status['loaded_code_verified'] and status['build_id']=='ff4ddc6a9c8ba407'
manifest=json.loads((r.config_path().parent/'builds'/(status['build_id']+'.json')).read_text(encoding='utf-8'))
matches=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in manifest['backend_sources'].items())
assert matches
switch=json.loads((OUT/'profile-switch.json').read_text(encoding='utf-8'));previous=None
for path in r.config_path().parent.glob('owner-history-*.bin'):
 old=BudgetStore(path).read()
 if old.get('authorized_from')==switch['previous_authorized_from']:
  # Historical audit only: never register or execute with an archived grant.
  previous=BudgetStore(r.config_path().parent/('sql-budget-'+old['enrollment_id']+'.bin')).read()
  assert previous['enrollment_id']==old['enrollment_id'] and previous['scope_hash']==old['scope_hash'] and sum(previous['attempts'].values())==previous['automatic']
  break
assert previous and previous['automatic']==switch['previous_native_total'] and cfg['scope_hash']==switch['previous_scope_hash']
live=json.loads((OUT/'live-owner-delivered.json').read_text(encoding='utf-8'))
linked={v['trace_id'] for v in live['cases']};events=[]
for line in Path(status['log_path']).read_text(encoding='utf-8').splitlines():
 v=json.loads(line)
 if v.get('trace_id') in linked:events.append(v)
attempts=[v for v in events if v.get('event')=='external_model_attempt']
responses=[v for v in events if v.get('event')=='provider_transport_completed']
now=datetime.now(timezone.utc)
report=dict(checked_utc=now.isoformat(),checked_tehran=now.astimezone(ZoneInfo('Asia/Tehran')).isoformat(),
 runtime=status,runtime_manifest_git_head=manifest['git_head'],disk_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
 disk_app_matches_runtime_manifest=matches,scope_hash=cfg['scope_hash'],sources=[x['entity'] for x in cfg['scope']['sources']] if isinstance(cfg['scope'].get('sources'),list) else list(cfg['scope'].get('sources',{})),
 authorization=dict(mode=cfg['mode'],active=True,cloud_policy=cfg['cloud_policy'],start_utc=cfg['authorized_from'],start_tehran=datetime.fromisoformat(cfg['authorized_from']).astimezone(ZoneInfo('Asia/Tehran')).isoformat(),end=None,quota=None),
 native=dict(current_epoch=state['automatic'],categories=state['attempts'],failed_subset=len(state['failed_ids']),previous_epoch=previous['automatic'],previous_epoch_categories=previous['attempts'],previous_epoch_ledger_preserved=True),
 acceptance=dict(result=live.get('result'),chat_http=live['http'],product_and_reference_sql_delta=live['sql_end']-live['sql_start'],provider_actual_transports=len(attempts),provider_completed=len(responses),provider_status_counts={str(code):sum(x.get('status_code')==code for x in responses) for code in set(x.get('status_code') for x in responses)},effective_models=sorted({str(x.get('provider'))+'/'+str(x.get('model')) for x in attempts})),
 browser='NOT_RUN',rag='FURTHER_WORK_DEFERRED',database_mutations=0)
(OUT/'delivery-final.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
