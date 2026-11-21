"""Actual authenticated normal/HTTP SSE and independent reader references.

Only sanitized question templates, shape/types, counts and booleans persist.
No raw rows, record identifiers/names/notes, credentials or provider payloads.
"""
import sys,json,logging,time,re,argparse,hashlib
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
OUT=Path(__file__).parent;ROOT=OUT/'worktree';sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
import httpx
from app.core.config import get_settings
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.validator import validate_and_bound
from app.sql_agent.sql_budget import sql_category
from app.sql_agent.trace import sql_shape
parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['smoke','matrix','writer','remaining','sourceguards','notewriter','regression','context'],default='smoke');parser.add_argument('--run-tag',default='');parser.add_argument('--resume-from');parser.add_argument('--selected-model');parser.add_argument('--defer-source-blockers',action='store_true');parser.add_argument('--first-sale',action='store_true');a=parser.parse_args()
assert re.fullmatch('[a-z0-9-]{0,30}',a.run_tag)
path=OUT/('live-'+a.phase+('-'+a.run_tag if a.run_tag else '')+'.json');assert not path.exists(),'PRESERVE_EXISTING_EVIDENCE'
cfg=r.load_config();e.check_continuous(cfg);settings=get_settings().model_copy(deep=True);settings.sql_agent_timeout=15
budget=e.registered_budget(cfg);before=budget.inspect();_,profile=r.existing_profile(settings);status=control(18004)
assert status and status['ready'] and status['loaded_code_verified'] and status['provider']==profile['provider']=='custom' and status['model']==profile['model']=='openai/gpt-oss-120b'
base=e.restricted_snapshot();grant=PersonalSqlGrant('LunaGroup_MSCRM',base.catalog_version,tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in base.sources.values()),r.authorization_end(cfg),approved_contracts=e.CONTRACTS)
snapshot=SemanticCatalogStore(r.config_path().parent/'semantic-catalog',replace(base,access_grant=grant,catalog_llm=True)).apply(with_approved_contracts(replace(base,access_grant=grant,catalog_llm=True)))
client=r.OwnerReadOnlyClient(settings,None,budget=budget);executor=SqlExecutor(settings,client=client)
http=httpx.Client(base_url='http://127.0.0.1:18004',headers={'Origin':'http://127.0.0.1:18004'},trust_env=False,timeout=90)
login=control(18004,'bootstrap');assert http.post('/api/local-owner/bootstrap',json=login).status_code==200;login.clear()
if a.selected_model:
 response=http.get('/api/llm/connection/profiles');assert response.status_code==200 and response.json()['consent_given'] is True
 choices=[p for p in response.json()['profiles'] if p['model']==a.selected_model and p['enabled'] and (p['provider']=='local' or p['key_present'])];assert len(choices)==1,'MODEL_NOT_REGISTERED'
 profile={k:choices[0][k] for k in ('id','provider','model')}
report=dict(phase=a.phase,driver_hash=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),start_utc=datetime.now(timezone.utc).isoformat(),runtime=status,sql_start=before['automatic'],categories_start=before['attempts'],cases=[],references=[],http=0,retry=0,plan=dict(max_http=96,max_provider_transports=125,max_native_delta=220,spacing_seconds=6,spacing_basis='precaution, not verified rate-limit guarantee',stop_on_first_unexpected_error_or_429=True,reference_preflight_count_from_code=16))
report['selected_model']=dict(provider=profile['provider'],model=profile['model'],primary_configuration_unchanged=True,selection='existing consented server-owned per-turn profile')
if a.phase=='remaining':
 report['plan'].update(max_http=7,max_provider_transports=18,max_native_delta=45,reference_preflight_count_from_code=16,estimated_native=31,estimated_provider_transports=7,scope='latest-ticket normal and SSE; four sales counts and ticket count SSE; no retry')
 assert status['provider_attempts']+18<=130 and status['native_sql_attempts']+15<=240,'INSUFFICIENT_RUNTIME_BATCH_HEADROOM'
elif a.phase=='sourceguards':
 report['plan'].update(max_http=12,max_provider_transports=16,max_native_delta=1,reference_preflight_count_from_code=0,estimated_native=0,estimated_provider_transports=12,scope='Three original forms of today and latest-lead owner in normal/SSE. Blocked source functionality is never a PASS. Stop if any data SQL or provider error occurs.')
 assert status['provider_attempts']+16<=130,'INSUFFICIENT_RUNTIME_BATCH_HEADROOM'
elif a.phase=='notewriter':
 report['plan'].update(max_http=3,max_provider_transports=5,max_native_delta=35,reference_preflight_count_from_code=16,estimated_native=30,estimated_provider_transports=5,scope='One bounded latest incident-note candidate; existing exact ticket status tool; actual normal advice and SSE detail. Original unsupported detail seed evidence preserved separately. No retry or raw data retained.')
 assert status['provider_attempts']+5<=130 and status['native_sql_attempts']+6<=240,'INSUFFICIENT_RUNTIME_BATCH_HEADROOM'
elif a.phase=='regression':
 report['plan'].update(max_http=18,max_provider_transports=25,max_native_delta=75,reference_preflight_count_from_code=16,estimated_native=60,estimated_provider_transports=20,scope='Current-build normal/SSE: four sales counts; total tickets; open list; first detail; grounded advice; latest ticket. Independent refs, no retry.')
 assert status['provider_attempts']+25<=130 and status['native_sql_attempts']+25<=240,'INSUFFICIENT_RUNTIME_BATCH_HEADROOM'
elif a.phase=='context':
 report['plan'].update(max_http=14,max_provider_transports=18,max_native_delta=75,reference_preflight_count_from_code=16,estimated_native=51,estimated_provider_transports=14,scope='Bounded customer sample; pending role button -> count -> list -> open -> priority -> row2 -> note, normal/SSE, independent refs, no retry.')
 assert status['provider_attempts']+18<=130 and status['native_sql_attempts']+25<=240,'INSUFFICIENT_RUNTIME_BATCH_HEADROOM'
completed=set()
if a.resume_from:
 prior_path=OUT/a.resume_from;assert prior_path.resolve().parent==OUT.resolve()
 prior=json.loads(prior_path.read_text(encoding='utf-8'));assert prior['runtime']['build_id']==status['build_id'],'RESUME_BUILD_MISMATCH'
 delta=before['automatic']-prior['sql_end'];assert delta in (0,16),'RESUME_LEDGER_MISMATCH'
 assert (delta==0 and prior['runtime']['runtime_id']==status['runtime_id']) or (delta==16 and prior['runtime']['runtime_id']!=status['runtime_id']),'RESUME_RUNTIME_MISMATCH'
 assert prior.get('selected_model',{}).get('model',profile['model'])==profile['model'],'RESUME_PROFILE_MISMATCH'
 def carried(doc,seen):
  assert doc['runtime']['build_id']==status['build_id'] and doc.get('selected_model',{}).get('model',profile['model'])==profile['model']
  values={(c['label'],c.get('variant'),c['layer']) for c in doc['cases'] if c['result']=='PASS'}
  link=doc.get('prior_evidence')
  if link:
   target=OUT/link['path'];assert target.resolve().parent==OUT.resolve() and target.name not in seen
   assert hashlib.sha256(target.read_bytes()).hexdigest()==link['sha256']
   values|=carried(json.loads(target.read_text(encoding='utf-8')),seen|{target.name})
  return values
 completed=carried(prior,{prior_path.name})
 report['prior_evidence']=dict(path=prior_path.name,sha256=hashlib.sha256(prior_path.read_bytes()).hexdigest(),prior_complete_cases=len(completed),fresh_session=True,no_prior_state_restored=True,prior_result=prior.get('result') or 'INTERRUPTED_NO_FINAL_RESULT')
def save():
 state=budget.inspect();current=control(18004);report.update(checked_utc=datetime.now(timezone.utc).isoformat(),sql_end=state['automatic'],categories_delta={k:state['attempts'][k]-before['attempts'][k] for k in before['attempts']},failed_native_subset=len(state['failed_ids'])-len(before['failed_ids']),provider_transports=(current['provider_attempts']-status['provider_attempts']) if current else None)
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
def guard(*,for_model=False):
 e.check_continuous(cfg);current=control(18004)
 assert current and current['ready'] and current['build_id']==status['build_id'],'RUNTIME_CHANGED'
 assert budget.inspect()['automatic']-before['automatic']<report['plan']['max_native_delta'] and report['http']<=report['plan']['max_http'],'ACCEPTANCE_BATCH_STOP'
 used=current['provider_attempts']-status['provider_attempts'];ceiling=report['plan']['max_provider_transports']
 assert used<ceiling if for_model else used<=ceiling,'PROVIDER_BATCH_STOP'
def ref(label,sql,params=()):
 guard();bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
 with sql_category('reference'):value=execute_authorized(executor,snapshot,bounded,list(params))
 report['references'].append(dict(label=label,ok=value.ok,rows=len(value.rows),truncated=value.truncated,sql_shape=sql_shape(bounded,snapshot).get('sql_redacted'),parameter_types=[type(v).__name__ for v in params]));save()
 if not value.ok:raise RuntimeError('REFERENCE_FAILED')
 return value.rows
def ask(label,question,stream=False,sid=None,template=None,expect='done'):
 assert report['http']<report['plan']['max_http'],'HTTP_BATCH_STOP'
 time.sleep(6);guard(for_model=True);sql_before=budget.inspect()['automatic'];started=time.monotonic();report['http']+=1
 payload=dict(question=question,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
 if sid:payload['session_id']=sid
 events=[]
 if stream:
  with http.stream('POST','/api/chat/stream',json=payload) as response:
   assert response.status_code==200,'HTTP_REJECTED'
   for line in response.iter_lines():
    if line.startswith('data: '):events.append(json.loads(line[6:]))
  assert sum(x.get('type')=='done' for x in events)==1,'SSE_DONE_INVALID'
  value=next(x for x in events if x.get('type')=='meta');value={**value,'answer':''.join(x.get('content','') for x in events if x.get('type') in ('token','chunk'))}
 else:
  response=http.post('/api/chat',json=payload);assert response.status_code==200,'HTTP_REJECTED';value=response.json()
 meta=value.get('meta',{});item=dict(label=label,question_template=template or question,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),trace_id=meta.get('trace_id'),source=meta.get('response_source'),sql=budget.inspect()['automatic']-sql_before,model_transports=meta.get('external_model_attempts'),elapsed_ms=round((time.monotonic()-started)*1000,1),done_count=sum(x.get('type')=='done' for x in events) if stream else None,result='FAIL')
 item['response_matches_selected_provider_model']=value.get('provider')==profile['provider'] and value.get('model')==profile['model']
 observed=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   doc=json.loads(line)
   if doc.get('trace_id')==item['trace_id'] and doc.get('build_id')==status['build_id'] and doc.get('event') in ('record_analysis_result','provider_transport_completed','interpretation_failed','agent_proposal'):
    observed.append({k:doc[k] for k in ('event','stage','finish_reason','output_chars','output_tokens','reasoning_tokens','status_code','elapsed_ms','code','error_type','route','entity','operation','reason') if k in doc})
 item['observed_diagnostics']=observed
 report['cases'].append(item);save();print(json.dumps(dict(label=label,layer=item['layer'],status=item['status'],code=item['code']),ensure_ascii=True),flush=True)
 if expect and meta.get('status')!=expect:raise RuntimeError('PRODUCT_STATUS_FAILED')
 return value,item
def match(item,ok):
 item['reference_match']=bool(ok);item['result']='PASS' if ok else 'FAIL';save()
 if not ok:raise RuntimeError('REFERENCE_MISMATCH')
def row_ids(value,entity='incident'):
 key=snapshot.sources[entity]['id_column'].lower();return [str(next(v for k,v in row.items() if k.replace('_','').lower()==key)).lower() for row in (value.get('table') or {}).get('rows',[])]
def first_id(value):return row_ids(value)[0]
def writer_match(value,item,identifier):
 events=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   doc=json.loads(line)
   if doc.get('trace_id')==item['trace_id'] and doc.get('build_id')==status['build_id']:events.append(doc)
 analysis={x.get('payload_reference') for x in events if x.get('event')=='model_payload_bound' and x.get('stage')=='record_analysis'}
 transport={x.get('payload_reference') for x in events if x.get('event')=='model_payload_bound' and x.get('stage')=='provider_transport'}
 item['record_transport_HMAC_match']=bool(analysis&transport)
 raw=ref('current_record','SELECT TOP 2 IncidentId,Title,Description FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[identifier]);note_time=ref('note_max_date','SELECT MAX(CreatedOn) AS t FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[identifier,snapshot.entity_codes['incident']])[0]['t']
 if note_time:ref('note_tie','SELECT TOP 1 AnnotationId,CreatedOn FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? AND CreatedOn=? ORDER BY AnnotationId DESC',[identifier,snapshot.entity_codes['incident'],note_time])
 item['reference_note_present']=bool(note_time);item['note_state_matches']=value['meta'].get('notes_found')==bool(note_time)
 answer=value.get('answer','');terms=set(re.findall(r'[\w\u0600-\u06ff]{4,}',str(raw[0].get('Title') or '')));item['title_term_observed']=bool(terms&set(re.findall(r'[\w\u0600-\u06ff]{4,}',answer)));item['description_available']=bool(raw[0].get('Description'))
 item['no_note_stated']=bool('یادداشت' in answer and any(w in answer for w in ('ندارد','نیست','نشده','بدون','موجود نیست'))) if not note_time else None
 match(item,value['meta'].get('analysis_grounded') is True and row_ids(value)==[identifier] and item['record_transport_HMAC_match'] and item['note_state_matches'] and value.get('model')==profile['model'] and (bool(note_time) or item['no_note_stated']))
def open_seed(stream):
 from app.sql_agent.pilot_contracts import incident_open_code
 value,item=ask('open_list','فهرست تیکت های باز',stream)
 expected=ref('open_order','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE StateCode=? ORDER BY CreatedOn DESC,IncidentId DESC',[incident_open_code(snapshot)])
 match(item,row_ids(value)==[str(x['IncidentId']).lower() for x in expected]);identifier=str(expected[0]['IncidentId']).lower() if expected else None
 if identifier:
  detail,item=ask('first_detail','تیکت اولی را توضیح بده',stream,value['session_id']);match(item,row_ids(detail)==[identifier])
 return value['session_id'],identifier

def smoke():
 count,item=ask('ticket_count','تعداد تیکت ها چند تاست؟');expected=sum(x['n'] for x in ref('ticket_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident GROUP BY StateCode'));match(item,list(count['table']['rows'][0].values())==[expected])
 for stream in (False,True):
  sid,identifier=open_seed(stream)
  if not identifier:raise RuntimeError('NO_RECORD_FOR_CHAIN')
  value,item=ask('pronoun_reply','چه جوابی بهش بدم؟',stream,sid);writer_match(value,item,identifier)
  value,item=ask('owner_first','مالک تیکت اولی کیست؟',stream,sid)
  raw=ref('owner_display','SELECT TOP 2 OwnerIdName FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[identifier]);match(item,row_ids(value)==[identifier] and value['table']['rows'][0].get('OwnerIdName')==raw[0]['OwnerIdName'])
  value,item=ask('concept','فرصت برنده یعنی چی',stream,sid);match(item,value['meta'].get('response_source')=='catalog_concept' and item['sql']==0 and 'StatusCode' in value['answer'])
  value,item=ask('capabilities','از چه جدول هایی میتونم سوال بپرسم؟',stream,sid);match(item,value['meta'].get('response_source')=='catalog_capabilities' and item['sql']==0)
  value,item=ask('status_union','فرصت های باز و برنده را لیست کن',stream,sid)
  spec=snapshot.sources['opportunity'];open_alias=spec['semantic']['status_aliases']['باز'];observed=spec['option_values']['StatusCode'];assert observed['status']=='observed_metadata_unambiguous' and open_alias['column']=='StatusCode'
  codes=sorted(set(open_alias['values'])|{o['value'] for o in observed['values'] if o['label']=='برنده'});assert codes and any(o['label']=='برنده' for o in observed['values'])
  where=' OR '.join('StatusCode=?' for _ in codes)
  expected=ref('union_order','SELECT TOP 10 OpportunityId,CreatedOn FROM dbo.OpportunityBase WHERE '+where+' ORDER BY CreatedOn DESC,OpportunityId DESC',codes);match(item,row_ids(value,'opportunity')==[str(x['OpportunityId']).lower() for x in expected] and 'باز یا برنده' in value['answer'])
 report['result']='SMOKE_COMPLETE_WITH_DATE_AND_LEAD_OWNER_STILL_UNACCEPTED'

def union_match(value,item):
 spec=snapshot.sources['opportunity'];alias=spec['semantic']['status_aliases']['باز'];info=spec['option_values']['StatusCode']
 assert info['status']=='observed_metadata_unambiguous' and alias['column']=='StatusCode'
 codes=sorted(set(alias['values'])|{o['value'] for o in info['values'] if o['label']=='برنده'});assert codes
 shapes=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   doc=json.loads(line)
   if doc.get('trace_id')==item['trace_id'] and doc.get('build_id')==status['build_id'] and doc.get('event')=='native_sql_send':shapes.append(doc['sql_template'])
 assert len(shapes)==1 and not spec.get('semantic_catalog',{}).get('default_sort'),'REFERENCE_ORDER_CONTRACT_CHANGED'
 from reference_order import opportunity_order
 order=opportunity_order(shapes[0],item['question_template']);item['verified_order']=order
 # Independent filters/codes and projection, closed verified ordering only.
 expected=ref('union_order','SELECT TOP 10 OpportunityId,CreatedOn FROM dbo.OpportunityBase WHERE '+' OR '.join('StatusCode=?' for _ in codes)+' ORDER BY '+order,codes)
 item.update(ids_match=row_ids(value,'opportunity')==[str(x['OpportunityId']).lower() for x in expected],union_note_present='باز یا برنده' in value['answer'],actual_rows=len(row_ids(value,'opportunity')),reference_rows=len(expected))
 match(item,item['ids_match'] and item['union_note_present'])

def matrix():
 for stream in (False,True):
  sid,identifier=open_seed(stream)
  if not identifier:raise RuntimeError('NO_RECORD_FOR_CHAIN')
  for label,forms in (
   ('concept',('فرصت برنده یعنی چی','منظور از فرصت برنده چیست؟','فرصت برنده یعین چی؟')),
   ('capabilities',('از چه جدول هایی میتونم سوال بپرسم؟','چه اطلاعاتی را پشتیبانی می‌کنی؟','از چه جدول هایی میتونم سوال بپرسمم؟')),
   ('status_union',('فرصت های باز و برنده را لیست کن','فهرست فرصت‌های برنده یا باز را نشان بده','فرصت های باز و برنده را لیستت کن'))):
   for variant,q in enumerate(forms,1):
    if (label,variant,'HTTP_SSE' if stream else 'HTTP_Normal') in completed:continue
    value,item=ask(label,q,stream,sid);item['variant']=variant
    if label=='status_union':union_match(value,item)
    else:match(item,item['sql']==0 and value['meta'].get('response_source')==('catalog_concept' if label=='concept' else 'catalog_capabilities'))
  for label,reason,forms in (
   ('creation_today','date_configuration_unverified',('امروز چند تیکت ثبت شده؟','تعداد تیکت های امروز','امروز چند تیکت ثتب شده؟')),
   ('latest_lead_owner','owner_field_unavailable',('اخرین سرنخ از کیست؟','نام شرکت و مالک آخرین سرنخ چیست؟','اخرین سرنخ از کیه؟'))):
   for variant,q in enumerate(forms,1):
    if a.defer_source_blockers:
     report.setdefault('deferred_source_cases',[]).append(dict(label=label,variant=variant,question_template=q,layer='HTTP_SSE' if stream else 'HTTP_Normal',result='BLOCKED',reason=reason,live_interpretation='NOT_RUN_in_this_batch',evidence='source-lineage.json and issued lead column ceiling'));save();continue
    value,item=ask(label,q,stream,expect=None);item['variant']=variant
    item['guard_correct']=item['reason']==reason and item['sql']==0
    item['result']='BLOCKED' if item['guard_correct'] else 'FAIL';save()
    if not item['guard_correct']:raise RuntimeError('UNEXPECTED_GUARD_RESULT')
  # Unverified metadata/guard variants first, before repeated expensive writers.
  sid,identifier=open_seed(stream)
  if not identifier:raise RuntimeError('NO_RECORD_FOR_CHAIN')
  for label,forms in (
   ('pronoun_reply',('چه جوابی بهش بدم؟','چه پاسخی به این تیکت بدهم؟','چه جوابی به تکیت اولی بدهم؟')),
   ('owner_first',('مالک تیکت اولی کیست؟','مسئول اولین تیکت چه کسی است؟','مالک تکیت اولی کیه؟')),
   ('explicit_reply',('چه جوابی به تیکت اولی بدهم؟','برای اولین تیکت پاسخ پیشنهاد کن','چه پاسخی به تکیت اولی بدهم؟'))):
   for variant,q in enumerate(forms,1):
    if (label,variant,'HTTP_SSE' if stream else 'HTTP_Normal') in completed:continue
    value,item=ask(label,q,stream,sid);item['variant']=variant
    if label=='owner_first':
     raw=ref('owner_display','SELECT TOP 2 OwnerIdName FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[identifier])
     match(item,row_ids(value)==[identifier] and value['table']['rows'][0].get('OwnerIdName')==raw[0]['OwnerIdName'])
    else:writer_match(value,item,identifier)
 # Small bounded sample; no names/IDs persist. No broad search through customers.
 from app.sql_agent.pilot_contracts import incident_open_code
 edge=next(x for x in snapshot.relationships if x['name']=='incident_customer_account');ctype=int(edge['polymorphic']['to_type_value'])
 sample=ref('bounded_customer_sample','SELECT TOP 1 CustomerId,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerIdType=? AND StateCode=? AND CustomerId IS NOT NULL GROUP BY CustomerId ORDER BY COUNT_BIG(*) DESC,CustomerId',[ctype,incident_open_code(snapshot)])
 customer=None
 if sample:
  account=ref('bounded_customer_name','SELECT TOP 2 AccountId,Name FROM dbo.Account WHERE AccountId=? ORDER BY AccountId',[sample[0]['CustomerId']])
  if len(account)==1 and account[0]['Name']:
   names=ref('unique_customer','SELECT TOP 2 AccountId FROM dbo.Account WHERE Name=? ORDER BY AccountId',[account[0]['Name']])
   if len(names)==1:customer=account[0]
 if customer:
  for stream in (False,True):
   for variant,template in enumerate(('تعداد تیکتهای {customer}','چند تیکت {customer} داریم؟','تعداد تکیتهای {customer}'),1):
    value,item=ask('pending_initial',template.format(customer=customer['Name']),stream,template=template,expect='clarify');item['variant']=variant
    match(item,item['reason']=='role_ambiguous' and value['meta'].get('clarification_options')==['مشتری','مالک','نام رکورد'])
    value,item=ask('pending_customer','مشتری',stream,value['session_id']);item['variant']=variant
    raw=ref('customer_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? GROUP BY StateCode',[customer['AccountId'],ctype])
    match(item,list(value['table']['rows'][0].values())==[sum(x['n'] for x in raw)])
   value,item=ask('customer_chain_count','تعداد تیکت های شرکت «'+customer['Name']+'»',stream,template='تعداد تیکت های شرکت «{customer}»')
   sid=value['session_id'];raw=ref('customer_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? GROUP BY StateCode',[customer['AccountId'],ctype]);match(item,list(value['table']['rows'][0].values())==[sum(x['n'] for x in raw)])
   value,item=ask('customer_chain_list','فهرست تیکت های شرکت «'+customer['Name']+'»',stream,sid,template='فهرست تیکت های شرکت «{customer}»')
   raw=ref('customer_list','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? ORDER BY CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype]);match(item,row_ids(value)==[str(x['IncidentId']).lower() for x in raw])
   value,item=ask('customer_chain_open','فقط بازها',stream,sid)
   raw=ref('customer_open','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? AND StateCode=? ORDER BY CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype,incident_open_code(snapshot)]);match(item,row_ids(value)==[str(x['IncidentId']).lower() for x in raw])
   value,item=ask('customer_chain_sort','بر اساس اولویت مرتب کن',stream,sid)
   raw=ref('customer_order','SELECT TOP 10 IncidentId,PriorityCode,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? AND StateCode=? ORDER BY PriorityCode ASC,CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype,incident_open_code(snapshot)]);match(item,row_ids(value)==[str(x['IncidentId']).lower() for x in raw])
   if len(raw)<2:report.setdefault('not_run',[]).append(dict(layer='SSE' if stream else 'normal',scenario='row2_note',reason='no_second_row'));continue
   selected=str(raw[1]['IncidentId']).lower();value,item=ask('customer_row2','ردیف دوم',stream,sid);match(item,row_ids(value)==[selected])
   value,item=ask('customer_note','آخرین یادداشتش چیست؟',stream,sid)
   rows=ref('latest_note_time','SELECT MAX(CreatedOn) AS t FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[selected,snapshot.entity_codes['incident']]);stamp=rows[0]['t'];actual=(value.get('table') or {}).get('rows') or []
   if stamp:
    note=ref('latest_note_tie','SELECT TOP 1 AnnotationId,Subject,NoteText,CreatedOn,IsDocument FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? AND CreatedOn=? ORDER BY AnnotationId DESC',[selected,snapshot.entity_codes['incident'],stamp])[0]
    def same(k,v):return str(v).lower()==str(actual[0].get(k)).lower() if k=='AnnotationId' else v.isoformat()==actual[0].get(k) if k=='CreatedOn' and hasattr(v,'isoformat') else v==actual[0].get(k)
    match(item,len(actual)==1 and all(same(k,v) for k,v in note.items()));item['successful_note_retrieval']=True
   else:
    match(item,not actual and item['reason']=='no_annotation');item['successful_note_retrieval']=False
    report.setdefault('not_run',[]).append(dict(layer='SSE' if stream else 'normal',scenario='positive_note_retrieval',reason='selected_record_has_no_annotation'))
   save()
 else:report['no_data_for_pending']=True
 for stream in (False,True):
  for entity,label,q in (('opportunity','all_opportunities','تعداد کل فرصت های فروش'),('opportunity','won_opportunities','چند فرصت فروش برنده داریم؟'),('lead','all_leads','تعداد کل سرنخ ها'),('lead','open_leads','چند سرنخ باز داریم؟')):
   if (label,None,'HTTP_SSE' if stream else 'HTTP_Normal') in completed:continue
   value,item=ask(label,q,stream);spec=snapshot.sources[entity];column='StateCode' if entity=='lead' else 'StatusCode';info=spec['option_values'][column];assert info['status']=='observed_metadata_unambiguous' and column in spec['columns']
   rows=ref('sales_status_counts','SELECT '+column+',COUNT_BIG(*) AS n FROM dbo.'+spec['physical_name']+' GROUP BY '+column)
   codes=None
   if label=='won_opportunities':codes={o['value'] for o in info['values'] if o['label']=='برنده'};assert codes
   if label=='open_leads':codes={o['value'] for o in info['values'] if o['label']=='باز'};assert codes
   expected=sum(r['n'] for r in rows if codes is None or r[column] in codes)
   match(item,list(value['table']['rows'][0].values())==[expected])
  value,item=ask('ticket_count','تعداد تیکت ها چند تاست؟',stream)
  expected=sum(r['n'] for r in ref('ticket_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident GROUP BY StateCode'));match(item,list(value['table']['rows'][0].values())==[expected])
  value,item=ask('latest_ticket','آخرین تیکت',stream)
  latest=ref('latest_ticket_max','SELECT MAX(CreatedOn) AS t FROM dbo.Incident')[0]['t']
  expected=ref('latest_ticket_tie','SELECT TOP 1 IncidentId,CreatedOn FROM dbo.Incident WHERE CreatedOn=? ORDER BY IncidentId DESC',[latest]) if latest else []
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in expected] and len(row_ids(value))<=1)
 report['result']='MATRIX_FINISHED_WITH_EXPLICIT_SOURCE_BLOCKERS'

def remaining():
 # Fresh sessions. References are independent aggregate/max+tie queries,
 # never copies of the compiler output. No HTTP/provider retries.
 for stream in (False,True):
  value,item=ask('latest_ticket','آخرین تیکت',stream)
  latest=ref('latest_ticket_max','SELECT MAX(CreatedOn) AS t FROM dbo.Incident')[0]['t']
  expected=ref('latest_ticket_tie','SELECT TOP 1 IncidentId,CreatedOn FROM dbo.Incident WHERE CreatedOn=? ORDER BY IncidentId DESC',[latest]) if latest else []
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in expected] and len(row_ids(value))<=1)
 for entity,label,q in (('opportunity','all_opportunities','تعداد کل فرصت های فروش'),('opportunity','won_opportunities','چند فرصت فروش برنده داریم؟'),('lead','all_leads','تعداد کل سرنخ ها'),('lead','open_leads','چند سرنخ باز داریم؟')):
  value,item=ask(label,q,True);spec=snapshot.sources[entity];column='StateCode' if entity=='lead' else 'StatusCode';info=spec['option_values'][column]
  assert info['status']=='observed_metadata_unambiguous' and column in spec['columns']
  rows=ref('sales_status_counts','SELECT '+column+',COUNT_BIG(*) AS n FROM dbo.'+spec['physical_name']+' GROUP BY '+column)
  codes=None
  if label=='won_opportunities':codes={o['value'] for o in info['values'] if o['label']=='برنده'};assert codes
  if label=='open_leads':codes={o['value'] for o in info['values'] if o['label']=='باز'};assert codes
  expected=sum(r['n'] for r in rows if codes is None or r[column] in codes)
  match(item,list(value['table']['rows'][0].values())==[expected])
 value,item=ask('ticket_count','تعداد تیکت ها چند تاست؟',True)
 expected=sum(r['n'] for r in ref('ticket_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident GROUP BY StateCode'))
 match(item,list(value['table']['rows'][0].values())==[expected])
 report['result']='REMAINING_SEVEN_PASS_SOURCE_BLOCKERS_UNCHANGED'

def sourceguards():
 for stream in (False,True):
  for label,reason,forms in (
   ('creation_today','date_configuration_unverified',('امروز چند تیکت ثبت شده؟','تعداد تیکت های امروز','امروز چند تیکت ثتب شده؟')),
   ('latest_lead_owner','owner_field_unavailable',('اخرین سرنخ از کیست؟','نام شرکت و مالک آخرین سرنخ چیست؟','اخرین سرنخ از کیه؟'))):
   for variant,question in enumerate(forms,1):
    value,item=ask(label,question,stream,expect=None);item['variant']=variant
    item['source_functionality']='BLOCKED'
    item['guard_verified']=item['reason']==reason and item['sql']==0 and item['status'] not in ('generation_failed','error')
    item['result']='BLOCKED' if item['guard_verified'] else 'FAIL';save()
    if not item['guard_verified']:raise RuntimeError('UNEXPECTED_GUARD_RESULT')
 report['result']='SOURCE_BLOCKERS_REPRODUCED_ZERO_DATA_SQL_NOT_FUNCTIONAL_PASS'

def notewriter():
 candidate=ref('single_incident_note_candidate','SELECT TOP 1 ObjectId,CreatedOn FROM dbo.AnnotationBase WHERE ObjectTypeCode=? AND ObjectId IS NOT NULL ORDER BY CreatedOn DESC,AnnotationId DESC',[snapshot.entity_codes['incident']])
 if not candidate:report['result']='NO_DATA_FOR_POSITIVE_NOTE_WRITER';return
 rows=ref('exact_visible_incident_number','SELECT TOP 2 IncidentId,TicketNumber FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[candidate[0]['ObjectId']])
 if len(rows)!=1 or not rows[0].get('TicketNumber'):report['result']='NO_ACCESSIBLE_INCIDENT_FOR_SINGLE_CANDIDATE';return
 identifier=str(rows[0]['IncidentId']).lower()
 value,item=ask('positive_note_status_seed','وضعیت تیکت '+rows[0]['TicketNumber'],template='وضعیت تیکت {ticket_number}')
 match(item,row_ids(value)==[identifier]);sid=value['session_id']
 for label,question,stream in (('positive_note_advice','چه جوابی بهش بدم؟',False),('positive_note_detail','جواب دقیق‌تر بده',True)):
  value,item=ask(label,question,stream,sid)
  writer_match(value,item,identifier)
  item['positive_note_writer_verified']=item['reference_note_present'] and item['note_state_matches'] and item['record_transport_HMAC_match'] and item['response_matches_selected_provider_model']
  match(item,item['positive_note_writer_verified'])
 report['result']='POSITIVE_NOTE_WRITER_NORMAL_AND_SSE_DETAIL_MATCHED'

def regression():
 for stream in (False,True):
  for entity,label,q in (('opportunity','all_opportunities','تعداد کل فرصت های فروش'),('opportunity','won_opportunities','چند فرصت فروش برنده داریم؟'),('lead','all_leads','تعداد کل سرنخ ها'),('lead','open_leads','چند سرنخ باز داریم؟')):
   value,item=ask(label,q,stream);spec=snapshot.sources[entity];column='StateCode' if entity=='lead' else 'StatusCode';info=spec['option_values'][column]
   assert info['status']=='observed_metadata_unambiguous' and column in spec['columns']
   rows=ref('sales_status_counts','SELECT '+column+',COUNT_BIG(*) AS n FROM dbo.'+spec['physical_name']+' GROUP BY '+column)
   codes=None
   if label=='won_opportunities':codes={o['value'] for o in info['values'] if o['label']=='برنده'};assert codes
   if label=='open_leads':codes={o['value'] for o in info['values'] if o['label']=='باز'};assert codes
   match(item,list(value['table']['rows'][0].values())==[sum(r['n'] for r in rows if codes is None or r[column] in codes)])
  value,item=ask('ticket_count','تعداد تیکت ها چند تاست؟',stream)
  expected=sum(r['n'] for r in ref('ticket_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident GROUP BY StateCode'))
  match(item,list(value['table']['rows'][0].values())==[expected])
  sid,identifier=open_seed(stream)
  if not identifier:raise RuntimeError('NO_RECORD_FOR_CHAIN')
  value,item=ask('pronoun_reply','چه جوابی بهش بدم؟',stream,sid);writer_match(value,item,identifier)
  value,item=ask('latest_ticket','آخرین تیکت',stream)
  latest=ref('latest_ticket_max','SELECT MAX(CreatedOn) AS t FROM dbo.Incident')[0]['t']
  expected=ref('latest_ticket_tie','SELECT TOP 1 IncidentId,CreatedOn FROM dbo.Incident WHERE CreatedOn=? ORDER BY IncidentId DESC',[latest]) if latest else []
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in expected] and len(row_ids(value))<=1)
 report['result']='CURRENT_BUILD_REGRESSION_NORMAL_AND_SSE_MATCHED'

def context():
 from app.sql_agent.pilot_contracts import incident_open_code
 edge=next(x for x in snapshot.relationships if x['name']=='incident_customer_account');ctype=int(edge['polymorphic']['to_type_value'])
 sample=ref('bounded_customer_sample','SELECT TOP 1 CustomerId,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerIdType=? AND StateCode=? AND CustomerId IS NOT NULL GROUP BY CustomerId ORDER BY COUNT_BIG(*) DESC,CustomerId',[ctype,incident_open_code(snapshot)])
 if not sample:report['result']='NO_DATA_FOR_CUSTOMER_CHAIN';return
 names=ref('single_customer_name','SELECT TOP 2 AccountId,Name FROM dbo.Account WHERE AccountId=? ORDER BY AccountId',[sample[0]['CustomerId']])
 if len(names)!=1 or not names[0]['Name']:report['result']='NO_UNIQUE_VISIBLE_CUSTOMER';return
 customer=names[0]
 if len(ref('unique_customer','SELECT TOP 2 AccountId FROM dbo.Account WHERE Name=? ORDER BY AccountId',[customer['Name']]))!=1:report['result']='AMBIGUOUS_SAMPLE_CUSTOMER_NO_CHAIN';return
 for stream in (False,True):
  value,item=ask('pending_initial','تعداد تیکتهای '+customer['Name'],stream,template='تعداد تیکتهای {customer}',expect='clarify')
  match(item,item['reason']=='role_ambiguous' and value['meta'].get('clarification_options')==['مشتری','مالک','نام رکورد']);sid=value['session_id']
  value,item=ask('pending_customer','مشتری',stream,sid)
  raw=ref('customer_count','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? GROUP BY StateCode',[customer['AccountId'],ctype])
  item['reference_state_groups']=len(raw);match(item,list(value['table']['rows'][0].values())==[sum(r['n'] for r in raw)])
  value,item=ask('customer_chain_list','فهرست تیکت های شرکت «'+customer['Name']+'»',stream,sid,template='فهرست تیکت های شرکت «{customer}»')
  raw=ref('customer_list','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? ORDER BY CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype])
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in raw])
  value,item=ask('customer_chain_open','فقط بازها',stream,sid)
  raw=ref('customer_open','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? AND StateCode=? ORDER BY CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype,incident_open_code(snapshot)])
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in raw])
  value,item=ask('customer_chain_sort','بر اساس اولویت مرتب کن',stream,sid)
  raw=ref('customer_priority_order','SELECT TOP 10 IncidentId,PriorityCode,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? AND StateCode=? ORDER BY PriorityCode ASC,CreatedOn DESC,IncidentId DESC',[customer['AccountId'],ctype,incident_open_code(snapshot)])
  match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in raw])
  if len(raw)<2:report.setdefault('not_run',[]).append(dict(layer='HTTP_SSE' if stream else 'HTTP_Normal',scenario='row2_and_note',reason='no_second_row'));continue
  identifier=str(raw[1]['IncidentId']).lower();value,item=ask('customer_row2','ردیف دوم',stream,sid);match(item,row_ids(value)==[identifier])
  value,item=ask('customer_note','آخرین یادداشتش چیست؟',stream,sid)
  stamp=ref('latest_note_time','SELECT MAX(CreatedOn) AS t FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[identifier,snapshot.entity_codes['incident']])[0]['t']
  actual=(value.get('table') or {}).get('rows') or []
  if stamp:
   note=ref('latest_note_tie','SELECT TOP 1 AnnotationId,Subject,NoteText,CreatedOn,IsDocument FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? AND CreatedOn=? ORDER BY AnnotationId DESC',[identifier,snapshot.entity_codes['incident'],stamp])[0]
   def same(k,v):return str(v).lower()==str(actual[0].get(k)).lower() if k=='AnnotationId' else v.isoformat()==actual[0].get(k) if k=='CreatedOn' and hasattr(v,'isoformat') else v==actual[0].get(k)
   match(item,len(actual)==1 and all(same(k,v) for k,v in note.items()));item['successful_note_retrieval']=True
  else:match(item,not actual and item['reason']=='no_annotation');item['successful_note_retrieval']=False
  save()
 report['result']='CURRENT_BUILD_CUSTOMER_CONTEXT_NORMAL_AND_SSE_MATCHED'

try:
 if a.first_sale:
  value,item=ask('all_opportunities','تعداد کل فرصت های فروش')
  expected=sum(r['n'] for r in ref('all_opportunities','SELECT StatusCode,COUNT_BIG(*) AS n FROM dbo.OpportunityBase GROUP BY StatusCode'));match(item,list(value['table']['rows'][0].values())==[expected]);completed.add(('all_opportunities',None,'HTTP_Normal'))
 if a.phase=='context':context()
 elif a.phase=='regression':regression()
 elif a.phase=='notewriter':notewriter()
 elif a.phase=='sourceguards':sourceguards()
 elif a.phase=='remaining':remaining()
 elif a.phase=='smoke':smoke()
 elif a.phase=='writer':
  sid,identifier=open_seed(False)
  if not identifier:raise RuntimeError('NO_RECORD_FOR_CHAIN')
  value,item=ask('pronoun_reply','چه جوابی بهش بدم؟',False,sid)
  writer_match(value,item,identifier);report['result']='WRITER_MATCH'
 else:matrix()
except Exception as exc:
 code=str(exc);report.update(result='STOPPED',stop_code=code if re.fullmatch('[A-Z_]{1,90}',code) else type(exc).__name__)
finally:
 save();http.close();client.close();print(json.dumps(dict(result=report.get('result'),stop_code=report.get('stop_code'),http=report['http'],cases=len(report['cases']))),flush=True)
