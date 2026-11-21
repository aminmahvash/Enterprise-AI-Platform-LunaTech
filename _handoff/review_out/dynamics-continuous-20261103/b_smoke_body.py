"""A smoke: real authenticated owner HTTP, independent SELECT references; no private output."""
import sys,logging,json,re,time
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
ROOT=Path(r'C:\Lunatech\review_out\dynamics-continuous-20261103\acceptance-worktree');OUT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
import httpx
from app.core.config import get_settings
from app.sql_agent import owner_runtime as runtime,owner_enrollment as enroll
from app.sql_agent.owner_local_control import control
from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
from app.sql_agent.catalog_metadata import CatalogMetadataReader
from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.validator import validate_and_bound
from app.sql_agent.sql_budget import sql_category

report=dict(start_utc=datetime.now(timezone.utc).isoformat(),cases=[],http_requests=0,model_probe=False,retry=0,
 plan=dict(max_http_turns=3,expected_reference_connection_preflight=16,metadata=2,reference=3,product_estimate=3,lookup_estimate=2,batch_sql_stop=40,provider_stop_on_first_error=True))
client=None;http=None

def save():
 report['end_utc']=datetime.now(timezone.utc).isoformat()
 if client:report['usage_end']=client.budget.inspect()
 # The ledger identifier and scope are already metadata, but do not duplicate the private ledger.
 for k in ('usage_start','usage_end'):
  if isinstance(report.get(k),dict):report[k]={x:report[k][x] for x in ('phase','automatic','owner','attempts','failed_ids','start','end','limits')}
 (OUT/'b-smoke.json').write_text(json.dumps(report,indent=2),encoding='utf-8')

def guard():
 enroll.check_continuous(cfg)
 if sum(budget.inspect()['attempts'].values())-initial>=40:raise RuntimeError('BATCH_SQL_STOP')
 status=control(18002)
 if not status or not status['ready'] or status['build_id']!=report['runtime']['build_id']:raise RuntimeError('RUNTIME_CHANGED')

def reference(sql,params=()):
 guard();bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
 with sql_category('reference'):r=execute_authorized(SqlExecutor(settings,client=client),snapshot,bounded,list(params))
 if not r.ok or r.truncated:raise RuntimeError('REFERENCE_REJECTED')
 return r.rows

def ask(label,question,sid=None):
 guard();payload=dict(question=question,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
 if sid:payload['session_id']=sid
 before=budget.inspect()['automatic'];start=time.monotonic();report['http_requests']+=1
 response=http.post('/api/chat',json=payload)
 if response.status_code!=200:raise RuntimeError('HTTP_REJECTED')
 value=response.json();meta=value.get('meta') or {}
 item=dict(label=label,layer='HTTP_Normal',status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),trace_id=meta.get('trace_id'),
  rows=len((value.get('table') or {}).get('rows') or []),sql_attempts=budget.inspect()['automatic']-before,elapsed_seconds=round(time.monotonic()-start,3),result='FAIL')
 report['cases'].append(item);save()
 if meta.get('status')!='done':raise RuntimeError('PRODUCT_NOT_DONE')
 return value,item

def ids(value,key):return [str(r[key]).lower() for r in (value.get('table') or {}).get('rows',[]) if key in r]

try:
 cfg=runtime.load_config();enroll.check_continuous(cfg);budget=enroll.registered_budget(cfg);initial=budget.inspect()['automatic'];report['usage_start']=budget.inspect()
 settings=get_settings().model_copy(deep=True);settings.sql_agent_timeout=min(settings.sql_agent_timeout,15)
 _,profile=runtime.existing_profile(settings)
 if profile['model']!='openai/gpt-oss-120b':raise RuntimeError('MODEL_CHANGED')
 report['runtime']=control(18002)
 if not report['runtime'] or not report['runtime']['ready'] or not report['runtime']['loaded_code_verified']:raise RuntimeError('RUNTIME_UNVERIFIED')
 report['provider']=dict(host='api.groq.com',model=profile['model']);report['scope_hash']=cfg['scope_hash']
 snapshot=enroll.restricted_snapshot();grant=PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in snapshot.sources.values()),runtime.authorization_end(cfg),approved_contracts=enroll.CONTRACTS)
 snapshot=with_approved_contracts(replace(snapshot,access_grant=grant));store=SemanticCatalogStore(runtime.config_path().parent/'semantic-catalog',snapshot);snapshot=store.apply(snapshot)
 client=runtime.OwnerReadOnlyClient(settings,None,budget=budget)
 metadata=CatalogMetadataReader(snapshot,client,settings)
 report['schema_checked']={}
 for entity,required in (('incident',('IncidentId','CreatedOn')),('opportunity',('OpportunityId','StatusCode'))):
  columns=metadata.column_metadata(entity)
  if not all(c in columns for c in required):raise RuntimeError('REQUIRED_SCHEMA_NOT_VERIFIED')
  report['schema_checked'][entity]={k:columns[k]['data_type'] for k in required}
 http=httpx.Client(base_url='http://127.0.0.1:18002',headers={'Origin':'http://127.0.0.1:18002'},trust_env=False,timeout=90)
 login=control(18002,'bootstrap')
 if not login or http.post('/api/local-owner/bootstrap',json=login).status_code!=200:raise RuntimeError('LOGIN_FAILED')
 login.clear();save()
 value,item=ask('sales_total','تعداد کل فرصتهای فروش')
 counts=reference('SELECT StatusCode,COUNT_BIG(*) AS n FROM dbo.OpportunityBase GROUP BY StatusCode')
 item['match']=value['table']['rows']==[{'total_count':sum(r['n'] for r in counts)}];item['result']='PASS' if item['match'] else 'FAIL';save()
 if not item['match']:raise RuntimeError('SALES_REFERENCE_MISMATCH')
 value,item=ask('latest_ticket_created','آخرین تیکت')
 # Independent maximum timestamp and key tie-breaker; no product SQL reused.
 rows=reference('SELECT MAX(CreatedOn) AS last_created FROM dbo.Incident');stamp=rows[0]['last_created']
 rows=reference('SELECT TOP 1 IncidentId FROM dbo.Incident WHERE CreatedOn = ? ORDER BY IncidentId DESC',[stamp]) if stamp is not None else reference('SELECT TOP 1 IncidentId FROM dbo.Incident WHERE CreatedOn IS NULL ORDER BY IncidentId DESC')
 expected=[str(r['IncidentId']).lower() for r in rows]
 item['match']=ids(value,'IncidentId')==expected;item['result']='PASS' if item['match'] else 'FAIL';save()
 if not item['match']:raise RuntimeError('LATEST_REFERENCE_MISMATCH')
 value,item=ask('first_row_detail','اولی را توضیح بده',value['session_id'])
 item['match']=bool(expected) and ids(value,'IncidentId')==expected;item['result']='PASS' if item['match'] else ('NOT_RUN' if not expected else 'FAIL');save()
 if not item['match']:raise RuntimeError('ROW_DETAIL_NOT_PROVEN')
 tracefile=Path(report['runtime']['log_path']);events=[json.loads(l) for l in tracefile.read_text(encoding='utf-8').splitlines()]
 report['trace_checks']=[]
 for item in report['cases']:
  linked=[e for e in events if e.get('trace_id')==item['trace_id']];names={e['event'] for e in linked}
  required={'request_started','native_sql_send','provider_transport_completed','request_finished'}
  report['trace_checks'].append(dict(label=item['label'],events=sorted(names),complete=required<=names))
 report['provider_transport_responses']=sum(e['event']=='provider_transport_completed' for e in events)
 report['result']='PASS' if all(x['complete'] for x in report['trace_checks']) else 'TRACE_INCOMPLETE'
except Exception as exc:
 text=str(exc);report['result']='STOPPED';report['stop_code']=text if re.fullmatch('[A-Z_]{1,80}',text) else type(exc).__name__
finally:
 save()
 if http:http.close()
 if client:client.close()
 print(json.dumps(dict(result=report.get('result'),stop_code=report.get('stop_code'),cases=report['cases']),ensure_ascii=False))
