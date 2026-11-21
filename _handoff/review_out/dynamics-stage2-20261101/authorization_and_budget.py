import ast,ctypes,json,os,pathlib,hashlib
from ctypes import wintypes
from datetime import datetime,timezone
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
mod=ast.parse((root/'backend/app/services/cloud_connection.py').read_text(encoding='utf-8'))
fn=next(n for n in mod.body if isinstance(n,ast.FunctionDef) and n.name=='_crypt')
ns=dict(ctypes=ctypes,wintypes=wintypes,os=os,ModelServiceError=RuntimeError)
exec(compile(ast.Module(body=[fn],type_ignores=[]),'<reviewed-dpapi-read-only>','exec'),ns)
p=pathlib.Path(os.environ['LOCALAPPDATA'])/'LunaTech/sql-agent-owner-pilot/owner.bin'
cfg=json.loads(ns['_crypt'](p.read_bytes(),decrypt=True))
parts=[(root/'backend/app'/n).read_bytes() if (root/'backend/app'/n).exists() else b'ABSENT:'+n.encode() for n in ('schema_catalog.json','sql_sources_config.json')]
result=dict(evidence='READ_ONLY_CONFIG_FIELDS_NO_PROFILE_OR_DSN_LOADED',registered_in_this_mission=False,
 current_authorized_until_utc=cfg['authorized_until'],current_authorized_until_tehran=datetime.fromisoformat(cfg['authorized_until']).astimezone(__import__('datetime').timezone(__import__('datetime').timedelta(hours=3,minutes=30))).isoformat(),
 expired=datetime.now(timezone.utc)>=datetime.fromisoformat(cfg['authorized_until']),
 config_modified_utc=datetime.fromtimestamp(p.stat().st_mtime,timezone.utc).isoformat(),
 registered_catalog_fingerprint=cfg['scope_hash'],final_catalog_fingerprint=hashlib.sha256(b''.join(parts)).hexdigest(),
 match=cfg['scope_hash']==hashlib.sha256(b''.join(parts)).hexdigest(),owner_bin_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
 writer_process='unknown',sql_in_writer_interval='unknown')
(out/'authorization-final.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if 'fingerprint' not in k and k!='owner_bin_sha256'}))
plan=dict(registered=False,actual_attempts_this_mission=dict(preflight=0,metadata=0,lookup=0,product=0,reference=0,failed=0),
 configured_shared_ceiling=60,automatic_ceiling=50,owner_reserve=10,remaining_attested=None,
 persistent_native_boundary_enforcement=False,deadline_registered=False,timeout_15s_attested=False,
 source_analysis=dict(permission_statements_per_successful_connection=13,statements_per_normal_executor_read=14,setup_and_runtime_verifications=26),
 scenario_estimates=[dict(priority=1,scenario='Case28 customer count/list/open plus independent reference in one mode',logical_reads=7,estimated_cursor_submissions=98),
 dict(priority=2,scenario='Case29 count then list plus one reference in one mode',logical_reads=5,estimated_cursor_submissions=70),
 dict(priority=3,scenario='row detail after seeded list',logical_reads=1,estimated_cursor_submissions=14),
 dict(priority=4,scenario='latest note after seeded current record',logical_reads=2,estimated_cursor_submissions=28),
 dict(priority=5,scenario='filtered Opportunity count plus reference',logical_reads=2,estimated_cursor_submissions=28),
 dict(priority=6,scenario='filtered Lead count plus reference',logical_reads=2,estimated_cursor_submissions=28)],
 exclusions='Estimates exclude bootstrap setup/runtime 26 submissions, retries, discovery, extra metadata, failures; no caching/permission check removal assumed',
 blockers=['formal_setup_rejects_changed_scope_after_connection_preflight','no_persistent_counter_at_all_cursor_execute_boundaries','full_counts_cost_unverified_guard_preserved','runtime_startup_grant_still_includes_activitypointer_base_ceiling'])
(out/'live-admission-budget-plan.json').write_text(json.dumps(plan,indent=2),encoding='utf-8')
