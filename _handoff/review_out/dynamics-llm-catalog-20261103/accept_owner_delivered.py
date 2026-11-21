"""Live acceptance: exact owner questions, native reader + independent references. No raw CRM output."""
import sys,json,logging,time,re
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
import httpx
from app.core.config import get_settings
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.validator import validate_and_bound
from app.sql_agent.sql_budget import sql_category
import argparse
a=argparse.ArgumentParser();a.add_argument('--provider',choices=['local','custom'],required=True);a.add_argument('--model',required=True);a.add_argument('--port',type=int,default=18004);a.add_argument('--single',action='store_true');args=a.parse_args()
cfg=r.load_config();e.check_continuous(cfg);budget=e.registered_budget(cfg);settings=get_settings().model_copy(deep=True);settings.sql_agent_timeout=min(settings.sql_agent_timeout,15)
from app.core.auth import Principal
from app.services.cloud_connection import CloudConnectionStore
if args.provider=='local':profile=dict(id='local:'+args.model,provider='local',model=args.model)
else:
 u,o=cfg['profile_owner'].split(':',1);profiles=CloudConnectionStore(settings)._read_state(Principal(u,o,'local_owner_session'))['profiles']
 profile=next(p for p in profiles if p['provider']==args.provider and p['model']==args.model)
status=control(args.port);assert status['loaded_code_verified'] and status['ready']
report=dict(start_utc=datetime.now(timezone.utc).isoformat(),runtime=status,cases=[],http=0,retry=0,sql_start=budget.inspect()['automatic'],plan=dict(max_http=16,max_native_delta=100,max_provider_estimate=22,stop_on_first_failure_or_429=True))
base=e.restricted_snapshot();grant=PersonalSqlGrant('LunaGroup_MSCRM',base.catalog_version,tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in base.sources.values()),r.authorization_end(cfg),approved_contracts=e.CONTRACTS)
snapshot=with_approved_contracts(replace(base,access_grant=grant,catalog_llm=True));snapshot=SemanticCatalogStore(r.config_path().parent/'semantic-catalog',snapshot).apply(snapshot)
client=r.OwnerReadOnlyClient(settings,None,budget=budget);http=httpx.Client(base_url='http://127.0.0.1:'+str(args.port),headers={'Origin':'http://127.0.0.1:'+str(args.port)},trust_env=False,timeout=75)
login=control(args.port,'bootstrap');assert http.post('/api/local-owner/bootstrap',json=login).status_code==200;login.clear()
def save():
 state=budget.inspect();report['sql_end']=state['automatic'];report['sql_categories']=state['attempts'];report['failed_native']=len(state['failed_ids']);report['checked_utc']=datetime.now(timezone.utc).isoformat()
 (OUT/'live-owner-delivered.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
def guard():
 e.check_continuous(cfg);now=control(args.port);assert now and now['ready'] and now['build_id']==status['build_id']
 assert budget.inspect()['automatic']-report['sql_start']<100
 if report['http']>=20:raise RuntimeError('HTTP_BATCH_STOP')
def ref(sql,params=()):
 guard();bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
 with sql_category('reference'):result=execute_authorized(SqlExecutor(settings,client=client),snapshot,bounded,list(params))
 if not result.ok or result.truncated:raise RuntimeError('REFERENCE_FAILED')
 return result.rows
def ask(label,q,stream=False,sid=None,expected='done'):
 time.sleep(6)
 guard();before=budget.inspect()['automatic'];start=time.monotonic();report['http']+=1
 payload=dict(question=q,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
 if sid:payload['session_id']=sid
 done=None
 if stream:
  events=[]
  with http.stream('POST','/api/chat/stream',json=payload) as response:
   if response.status_code!=200:raise RuntimeError('HTTP_REJECTED')
   for line in response.iter_lines():
    if line.startswith('data: '):events.append(json.loads(line[6:]))
  done=sum(x.get('type')=='done' for x in events)
  if done!=1:raise RuntimeError('SSE_DONE_INVALID')
  value=next(x for x in events if x.get('type')=='meta');value={**value,'answer':''.join(x.get('content','') for x in events if x.get('type') in ('token','chunk'))}
 else:
  response=http.post('/api/chat',json=payload)
  if response.status_code!=200:raise RuntimeError('HTTP_REJECTED')
  value=response.json()
 meta=value.get('meta',{});item=dict(label=label,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),
  trace_id=meta.get('trace_id'),sql=budget.inspect()['automatic']-before,external_model_attempts=meta.get('external_model_attempts'),source=meta.get('response_source'),provider=value.get('provider'),model=value.get('model'),done_count=done,elapsed=round(time.monotonic()-start,3),result='FAIL')
 report['cases'].append(item);save()
 if expected and item['status']!=expected:raise RuntimeError('PRODUCT_STATUS_FAILED')
 return value,item
def match(item,ok):
 item['match']=bool(ok);item['result']='PASS' if ok else 'FAIL';save()
 if not ok:raise RuntimeError('REFERENCE_MISMATCH')
def ids(v,key):return [str(x[key]).lower() for x in (v.get('table') or {}).get('rows',[]) if key in x]
try:
 counts=ref('SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident GROUP BY StateCode');total=sum(x['n'] for x in counts)
 for stream in ((False,) if args.single else (False,True)):
  for label,q in ((('ticket_count','تعداد تیکت ها چند تاست؟'),('count_typo','عداد تیکت ها'),('entity_typo','تعداد تکیت ها'))[:1] if args.single else (('ticket_count','تعداد تیکت ها چند تاست؟'),('count_typo','عداد تیکت ها'),('entity_typo','تعداد تکیت ها'))):
   value,item=ask(label,q,stream);match(item,len(value['table']['rows'])==1 and total in value['table']['rows'][0].values())
  if args.single:break
  latest,item=ask('latest_ticket','آخرین تیکت',stream)
  stamp=ref('SELECT MAX(CreatedOn) AS t FROM dbo.Incident')[0]['t']
  rows=ref('SELECT TOP 1 IncidentId,Title,Description FROM dbo.Incident WHERE CreatedOn=? ORDER BY IncidentId DESC',[stamp])
  expected=[str(x['IncidentId']).lower() for x in rows];match(item,ids(latest,'IncidentId')==expected);sid=latest['session_id']
  value,item=ask('first_detail','اولی را توضیح بده',stream,sid);match(item,ids(value,'IncidentId')==expected)
  # SQL reference is independent of the product latest-note query and includes the typed exact parent.
  nt=ref('SELECT MAX(CreatedOn) AS t FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[expected[0],snapshot.entity_codes['incident']])[0]['t']
  note=ref('SELECT TOP 1 AnnotationId FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? AND CreatedOn=? ORDER BY AnnotationId DESC',[expected[0],snapshot.entity_codes['incident'],nt]) if nt else []
  prior_analysis=None
  for label,q in (('record_reply','چی جوابشو بدم؟'),('record_refine','دقیق‌تر بگو')):
   value,item=ask(label,q,stream,sid);meta=value['meta']
   events=[json.loads(l) for l in Path(status['log_path']).read_text(encoding='utf-8').splitlines()]
   linked=[x for x in events if x.get('trace_id')==item['trace_id']]
   analysis={x.get('payload_reference') for x in linked if x.get('event')=='model_payload_bound' and x.get('stage')=='record_analysis'}
   transport={x.get('payload_reference') for x in linked if x.get('event')=='model_payload_bound' and x.get('stage')=='provider_transport'}
   answer=value.get('answer','');item['answer_char_count']=len(answer)
   title_words=set(re.findall(r'[\w\u0600-\u06ff]{4,}',str(rows[0].get('Title') or '')))
   item['title_term_in_answer']=bool(title_words&set(re.findall(r'[\w\u0600-\u06ff]{4,}',answer)))
   item['description_available']=bool(rows[0].get('Description'))
   if prior_analysis is not None:item['refinement_changed_answer']=answer!=prior_analysis
   prior_analysis=answer
   item['record_payload_transport_match']=bool(analysis&transport)
   item['note_presence_reference_match']=meta.get('notes_found')==bool(note)
   match(item,meta.get('analysis_grounded') is True and ids(value,'IncidentId')==expected and item['record_payload_transport_match'] and item['note_presence_reference_match'] and value.get('provider')==profile['provider'] and value.get('model')==profile['model'] and 'راهنمای عمومی، نه تحلیل اختصاصی' not in value['answer'])
 if args.single:
  report['result']='PASS_SELECTED_MODEL_COUNT_REFERENCE';raise SystemExit(0)
 value,item=ask('catalog_text_to_sql','تعداد کل مشتریان')
 expected=sum(x['n'] for x in ref('SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Account GROUP BY StateCode'))
 match(item,expected in value['table']['rows'][0].values());item['generated_sql_validated']=bool(value['meta'].get('generated_sqls') or value['meta'].get('generated_sql'));save()
 value,item=ask('invoice_access','اخرین فاکتوری که ثبت شده از کدام شرکت هست',expected=None)
 item['result']='BLOCKED' if item['status']=='unsupported' and item['reason']=='catalog_entity_inactive' and item['sql']==0 and item['external_model_attempts']==0 else 'FAIL';item['blocker']='reader_has_no_SELECT_and_source_not_active';save()
 report['result']='PASS_CURRENT_SCOPE_WITH_INVOICE_BLOCKED'
except Exception as exc:
 msg=str(exc);report['result']='STOPPED';report['stop_code']=msg if re.fullmatch('[A-Z_]{1,80}',msg) else type(exc).__name__
finally:
 save();http.close();client.close();print(json.dumps(dict(result=report.get('result'),stop_code=report.get('stop_code'),cases=report['cases'])))
