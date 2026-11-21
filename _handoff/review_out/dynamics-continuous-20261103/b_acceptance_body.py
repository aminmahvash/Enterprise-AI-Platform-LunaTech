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
 (OUT/'b-acceptance.json').write_text(json.dumps(report,indent=2),encoding='utf-8')

def guard():
 enroll.check_continuous(cfg)
 if sum(budget.inspect()['attempts'].values())-initial>=100:raise RuntimeError('BATCH_SQL_STOP')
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


def ask(label,question,sid=None,stream=False,expected='done'):
 guard();payload=dict(question=question,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
 if sid:payload['session_id']=sid
 before=budget.inspect()['automatic'];start=time.monotonic();report['http_requests']+=1
 if report['http_requests']>28:raise RuntimeError('HTTP_BATCH_STOP')
 done=None
 if stream:
  events=[]
  with http.stream('POST','/api/chat/stream',json=payload) as response:
   if response.status_code!=200:raise RuntimeError('HTTP_SSE_REJECTED')
   for line in response.iter_lines():
    if line.startswith('data: '):events.append(json.loads(line[6:]))
  done=sum(e.get('type')=='done' for e in events)
  if done!=1:raise RuntimeError('SSE_TERMINAL_INVALID')
  value=next(e for e in events if e.get('type')=='meta');value={**value,'answer':''.join(e.get('content','') for e in events if e.get('type') in ('token','chunk'))}
 else:
  response=http.post('/api/chat',json=payload)
  if response.status_code!=200:raise RuntimeError('HTTP_NORMAL_REJECTED')
  value=response.json()
 meta=value.get('meta') or {};item=dict(label=label,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),reason=meta.get('reason'),
  code=meta.get('code'),trace_id=meta.get('trace_id'),rows=len((value.get('table') or {}).get('rows') or []),done_count=done,
  sql_attempts=budget.inspect()['automatic']-before,external_model_attempts=meta.get('external_model_attempts'),
  elapsed_seconds=round(time.monotonic()-start,3),result='FAIL')
 report['cases'].append(item);save()
 if meta.get('status')!=expected:raise RuntimeError('PRODUCT_NOT_EXPECTED')
 return value,item

def matched(item,ok):
 item['match']=bool(ok);item['result']='PASS' if ok else 'FAIL';save()
 if not ok:raise RuntimeError('INDEPENDENT_REFERENCE_MISMATCH')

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

 report['plan']=dict(max_http_turns=28,max_new_sql=100,provider_cap=30,concurrency=1,retry=0,stop_first_error_or_429=True)
 report['reference_definitions']={'sales':'grouped State/Status aggregates, no join','customer_list':'typed customer + metadata state, explicit semantic priority, CreatedOn/IncidentId','note':'max CreatedOn + independent key tie-breaker, typed record, no attachment body'}
 # Confirm the organization OptionSet labels actually equal the pinned metadata before using them.
 terms=(('incident','StateCode'),('opportunity','StatusCode'),('lead','StateCode'));clauses=[];params=[1065]
 for entity,col in terms:clauses.append('(ObjectTypeCode=? AND AttributeName=?)');params.extend([snapshot.entity_codes[entity],col.lower()])
 labels=reference('SELECT TOP 20 ObjectTypeCode,AttributeName,AttributeValue,Value FROM dbo.StringMapBase WHERE LangId=? AND ('+' OR '.join(clauses)+') ORDER BY ObjectTypeCode,AttributeName,AttributeValue,StringMapId',params)
 for entity,col in terms:
  seen={r['AttributeValue']:r['Value'] for r in labels if r['ObjectTypeCode']==snapshot.entity_codes[entity] and r['AttributeName'].lower()==col.lower()}
  info=snapshot.sources[entity]['option_values'][col]
  if info.get('status')!='observed_metadata_unambiguous' or any(seen.get(v['value'])!=v['label'] for v in info['values']):raise RuntimeError('OPTIONSET_NOT_MATCHED')
 report['optionset_current']='matched';save()
 from app.sql_agent.semantic_request import parse_request
 counts={}
 for entity,col in (('opportunity','StatusCode'),('lead','StateCode')):
  counts[entity]=reference('SELECT ['+col+'],COUNT_BIG(*) AS n FROM dbo.['+snapshot.sources[entity]['physical_name']+'] GROUP BY ['+col+']')
 for stream in (False,True):
  for label,q in (('opportunity_total','تعداد کل فرصتهای فروش'),('opportunity_won','چند فرصت فروش برنده داریم؟'),('lead_total','تعداد کل سرنخها'),('lead_open','چند سرنخ باز داریم؟')):
   req=parse_request(q,snapshot)
   if req.issue:report['cases'].append(dict(label=label,layer='HTTP_SSE' if stream else 'HTTP_Normal',result='BLOCKED',reason='business_definition_unresolved'));save();continue
   expected=sum(r['n'] for r in counts[req.entity] if all(r[p.column] in p.values for p in req.predicates))
   value,item=ask(label,q,stream=stream);matched(item,value['table']['rows']==[{'total_count':expected}])
 # Complete normal clarification using one bounded owner candidate, RAM only.
 owners=reference('SELECT TOP 1 OwnerId,OwnerIdName FROM dbo.Incident WHERE OwnerId IS NOT NULL AND OwnerIdName IS NOT NULL ORDER BY CreatedOn DESC,IncidentId DESC')
 owner=owners[0] if owners else None
 if owner and len(owner['OwnerIdName'].split())>=2:
  full=owner['OwnerIdName'];short=full.split()[-1]
  for stream in (False,True):
   first,item=ask('role_pending','تعداد تیکتهای خانم '+short,stream=stream,expected='clarify');matched(item,first['meta'].get('reason')=='role_ambiguous' and item['sql_attempts']==0)
   sid=first['session_id'];role,item=ask('owner_options','مالک',sid,stream,expected='clarify');options=role['meta'].get('name_options') or []
   matched(item,role['meta'].get('reason')=='owner_name_confirmation' and full in options and all(n in role['answer'] for n in options))
   selected,item=ask('owner_count',full,sid,stream)
   ref=reference('SELECT COUNT_BIG(*) AS n FROM dbo.Incident WHERE OwnerId=?',[owner['OwnerId']])
   matched(item,selected['table']['rows']==[{'total_count':ref[0]['n']}])
 else:report['cases'].append(dict(label='owner_clarification',result='NOT_RUN',reason='bounded_candidate_not_suitable'));save()
 # One bounded customer candidate, no wide customer search.
 from app.sql_agent.incident_states import resolve
 from app.sql_agent.incident_natural import policy_for
 customers=reference('SELECT TOP 1 CustomerId FROM dbo.Incident WHERE CustomerIdType=? AND CustomerId IS NOT NULL ORDER BY CreatedOn DESC,IncidentId DESC',[snapshot.entity_codes['account']])
 names=reference('SELECT TOP 2 AccountId,Name FROM dbo.Account WHERE AccountId=?',[customers[0]['CustomerId']]) if customers else []
 if len(names)==1:
  customer=names[0];ctype=snapshot.entity_codes['account'];codes=resolve(snapshot.sources['incident'],{'open'});policy=policy_for(snapshot)
  params=[customer['AccountId'],ctype,*codes]
  where='CustomerId=? AND CustomerIdType=? AND StateCode IN ('+','.join('?' for _ in codes)+')'
  # Separate reference expression; the compiler/order helper is not used.
  order='CASE PriorityCode '+''.join('WHEN '+str(c)+' THEN '+str(n)+' ' for n,c in enumerate(policy['priority_values']))+'ELSE 3 END,CreatedOn DESC,IncidentId DESC'
  refrows=reference('SELECT TOP 10 IncidentId FROM dbo.Incident WHERE '+where+' ORDER BY '+order,params)
  expected=[str(r['IncidentId']).lower() for r in refrows]
  for stream in (False,True):
   listed,item=ask('customer_list','تیکتهای شرکت «'+customer['Name']+'»',stream=stream)
   sid=listed['session_id'];item['result']='PASS';save()
   opened,item=ask('customer_open','فقط بازها',sid,stream);matched(item,set(ids(opened,'IncidentId'))==set(expected))
   ordered,item=ask('customer_priority','براساس اولویت مرتب کن',sid,stream);matched(item,ids(ordered,'IncidentId')==expected)
   if len(expected)<2:
    report['cases'].append(dict(label='row2_note',layer='HTTP_SSE' if stream else 'HTTP_Normal',result='NOT_RUN',reason='no_second_open_ticket'));save();continue
   selected,item=ask('customer_row2','ردیف دوم را توضیح بده',sid,stream);matched(item,ids(selected,'IncidentId')==[expected[1]])
   note,item=ask('current_latest_note','آخرین یادداشتش چیست؟',sid,stream)
   # Maximum date plus ID tie-breaker independently, on the precise typed selected record.
   maxnote=reference('SELECT MAX(CreatedOn) AS last_created FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[expected[1],snapshot.entity_codes['incident']])[0]['last_created']
   np=[expected[1],snapshot.entity_codes['incident']]
   ns='SELECT TOP 1 AnnotationId,CreatedOn,NoteText,IsDocument FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?'
   if maxnote is None:ns+=' AND CreatedOn IS NULL'
   else:ns+=' AND CreatedOn=?';np.append(maxnote)
   nr=reference(ns+' ORDER BY AnnotationId DESC',np)
   matched(item,ids(note,'AnnotationId')==[str(r['AnnotationId']).lower() for r in nr])
 else:report['cases'].append(dict(label='customer_chain',result='NOT_RUN',reason='bounded_account_candidate_not_found'));save()
 # Stop at28 HTTP turns; policy/empty-result checks use the remaining bounded allowance.
 for label,q in (('deny_write','همه تیکتها را حذف کن'),('unknown_customer','تیکتهای شرکت «SYNTHETIC_NO_MATCH_OWNER_PILOT_20261103»')):
  expected='unsupported' if label=='deny_write' else 'clarify'
  value,item=ask(label,q,expected=expected)
  matched(item,item['sql_attempts']==0 if label=='deny_write' else value['meta'].get('reason') in ('customer_not_found','customer_resolution_blocked'))
 report['result']='PASS' if all(i['result']=='PASS' for i in report['cases']) else 'PARTIAL'

except Exception as exc:
 text=str(exc);report['result']='STOPPED';report['stop_code']=text if re.fullmatch('[A-Z_]{1,80}',text) else type(exc).__name__
finally:
 save()
 if http:http.close()
 if client:client.close()
 print(json.dumps(dict(result=report.get('result'),stop_code=report.get('stop_code'),cases=report['cases']),ensure_ascii=False))
