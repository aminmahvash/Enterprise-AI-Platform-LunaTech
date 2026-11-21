"""Actual authenticated normal/HTTP SSE and independent reader references.

Only sanitized question templates, shape/types, counts and booleans persist.
No raw rows, record identifiers/names/notes, credentials or provider payloads.
"""
import sys,json,logging,time,re,argparse,hashlib
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
OUT=Path(__file__).parent;ROOT=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree');sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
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
parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=['chain','variants','probe','guidance','handoff'],default='chain');parser.add_argument('--run-tag',default='');parser.add_argument('--selected-model');parser.add_argument('--spacing',type=float,default=20);a=parser.parse_args();a.resume_from=None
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
report['plan'].update(max_http=90,max_provider_transports=120,max_native_delta=220,spacing_seconds=a.spacing,variant_contract='original plus three alternatives per initial failure; each variant labelled')
reference_native=0
variant='original'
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
 state=budget.inspect();current=control(18004);report.update(checked_utc=datetime.now(timezone.utc).isoformat(),sql_end=state['automatic'],categories_delta={k:state['attempts'][k]-before['attempts'][k] for k in before['attempts']},failed_native_subset=len(state['failed_ids'])-len(before['failed_ids']),reference_native_attempts=reference_native,provider_transports=(current['provider_attempts']-status['provider_attempts']) if current else None)
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
def guard(*,for_model=False):
 e.check_continuous(cfg);current=control(18004)
 assert current and current['ready'] and current['build_id']==status['build_id'],'RUNTIME_CHANGED'
 assert current['native_sql_attempts']-status['native_sql_attempts']+reference_native<report['plan']['max_native_delta'] and report['http']<=report['plan']['max_http'],'ACCEPTANCE_BATCH_STOP'
 used=current['provider_attempts']-status['provider_attempts'];ceiling=report['plan']['max_provider_transports']
 assert used<ceiling if for_model else used<=ceiling,'PROVIDER_BATCH_STOP'
def ref(label,sql,params=()):
 guard();bounded=validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=12000)
 global reference_native
 from app.sql_agent.trace import measured_request
 with measured_request('independent-reference') as counts:
  with sql_category('reference'):value=execute_authorized(executor,snapshot,bounded,list(params))
 reference_native+=counts.get('native_sql_attempts',0)
 report['references'].append(dict(label=label,ok=value.ok,rows=len(value.rows),truncated=value.truncated,sql_shape=sql_shape(bounded,snapshot).get('sql_redacted'),parameter_types=[type(v).__name__ for v in params]));save()
 if not value.ok:raise RuntimeError('REFERENCE_FAILED')
 return value.rows
def ask(label,question,stream=False,sid=None,template=None,expect='done'):
 assert report['http']<report['plan']['max_http'],'HTTP_BATCH_STOP'
 time.sleep(a.spacing);guard(for_model=True);sql_before=budget.inspect()['automatic'];started=time.monotonic();report['http']+=1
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
 meta=value.get('meta',{});item=dict(label=label,variant=variant,selected_provider=profile['provider'],selected_model=profile['model'],header_build=response.headers.get('x-lunatech-build'),header_port=response.headers.get('x-lunatech-port'),question_template=template or question,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),trace_id=meta.get('trace_id'),source=meta.get('response_source'),sql=meta.get('native_sql_attempts'),model_transports=meta.get('external_model_attempts'),elapsed_ms=round((time.monotonic()-started)*1000,1),done_count=sum(x.get('type')=='done' for x in events) if stream else None,result='FAIL')
 item['response_matches_selected_provider_model']=value.get('provider')==profile['provider'] and value.get('model')==profile['model']
 observed=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   doc=json.loads(line)
   if doc.get('trace_id')==item['trace_id'] and doc.get('build_id')==status['build_id'] and doc.get('event') in ('record_analysis_result','provider_transport_completed','external_model_attempt','interpretation_failed','agent_proposal','semantic_slots','provider_json_rejected','request_finished'):
    observed.append({k:doc[k] for k in ('event','provider','model','stage','finish_reason','output_chars','output_tokens','reasoning_tokens','status_code','elapsed_ms','code','error_type','route','entity','operation','reason','reference_kind','role','topic_action','requested_field','clarification','date_period','contract_field','context_before','context_after') if k in doc})
 item['observed_diagnostics']=observed
 report['cases'].append(item);save();print(json.dumps(dict(label=label,layer=item['layer'],status=item['status'],code=item['code']),ensure_ascii=True),flush=True)
 if item['header_build']!=status['build_id'] or item['header_port']!='18004':raise RuntimeError('RESPONSE_RUNTIME_MISMATCH')
 if meta.get('status') in ('generation_failed','timeout','execution_failed','pipeline_failed'):raise RuntimeError('PRODUCT_OR_PROVIDER_FAILED')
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

CUSTOMER='ساتین'
PERSON='شیخی'
def template(question):return question.replace(CUSTOMER,'{customer}').replace(PERSON,'{person}')
def open_code():
 info=snapshot.sources['incident']['option_values']['StateCode'];assert info['status']=='observed_metadata_unambiguous'
 codes={v['value'] for v in info['values'] if v['label'] in ('فعال','باز')};assert len(codes)==1
 return next(iter(codes))
def customer_oracle():
 edge=next(x for x in snapshot.relationships if x['name']=='incident_customer_account')
 rows=ref('exact_customer_identity','SELECT TOP 2 AccountId FROM dbo.Account WHERE Name=? ORDER BY AccountId',[CUSTOMER])
 if len(rows)!=1:raise RuntimeError('REFERENCE_CUSTOMER_NOT_UNIQUE')
 return rows[0]['AccountId'],int(edge['polymorphic']['to_type_value'])
def customer_list(value,item,cid,ctype):
 rows=ref('customer_created_order','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? ORDER BY CreatedOn DESC,IncidentId DESC',[cid,ctype])
 match(item,row_ids(value)==[str(r['IncidentId']).lower() for r in rows])
def chain():
 questions=['سلام','تیکت های باز رو لیست کن','اولی چیه؟','اولی را توضیح بده',
 'برای درست کردنش در داینامیکس باید چیکار کنم؟','چقدر طول میکشه تا این رو درستش کنم؟',
 'شماره های شرکت '+CUSTOMER+' رو بده','مشتری','شماره یی که برای مدیر '+CUSTOMER+' هست را بده',
 'تیکت های '+CUSTOMER+' رو نشون بده','مشتری','تیکت های '+CUSTOMER,'مشتری',
 'چندتا از تیکت هاش بازه؟','مشتری','اخریش چی بود؟؟',PERSON+' چند تیکت جواب داده؟']
 for stream in (False,True):
  sid=None;identifier=None;customer=None
  for turn,question in enumerate(questions,1):
   value,item=ask('owner_turn_'+str(turn),question,stream,sid,template=template(question),expect=None);sid=value['session_id'];item['owner_turn']=turn
   if turn==1:match(item,item['status']=='done' and item['sql']==0)
   elif turn==2:
    rows=ref('open_ticket_order','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE StateCode=? ORDER BY CreatedOn DESC,IncidentId DESC',[open_code()])
    match(item,item['status']=='done' and row_ids(value)==[str(r['IncidentId']).lower() for r in rows]);identifier=str(rows[0]['IncidentId']).lower() if rows else None
   elif turn in (3,4):match(item,item['status']=='done' and identifier is not None and row_ids(value)==[identifier])
   elif turn in (5,6):
    writer_match(value,item,identifier);item['crm_grounded']=True
   elif turn==7:
    if item['status']=='done':
     expected=ref('company_phone','SELECT TOP 2 AccountId,Telephone1 FROM dbo.Account WHERE Name=? ORDER BY AccountId',[CUSTOMER])
     match(item,len(expected)==1 and len(value['table']['rows'])==1 and value['table']['rows'][0].get('Telephone1')==expected[0].get('Telephone1'))
    else:match(item,item['status']=='clarify' and item['reason']=='number_kind_ambiguous' and item['sql']==0)
   elif turn==8:match(item,item['status']=='clarify' and item['reason'] in ('number_kind_ambiguous','no_pending_choice') and item['sql']==0)
   elif turn==9:match(item,item['status']=='unsupported' and item['reason']=='unsupported_relation' and item['sql']==0)
   elif turn in (11,13):match(item,item['status']=='clarify' and item['reason']=='no_pending_choice' and item['sql']==0)
   elif turn in (10,12):
    if customer is None:customer=customer_oracle()
    customer_list(value,item,*customer)
    match(item,item['status']=='done' and value['meta'].get('intent')=='DATA' and value['meta']['row_count']==len(value['table']['rows']))
   elif turn==14:
    if customer is None:customer=customer_oracle()
    rows=ref('customer_states','SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Incident WHERE CustomerId=? AND CustomerIdType=? GROUP BY StateCode',list(customer))
    expected=sum(r['n'] for r in rows if r['StateCode']==open_code())
    match(item,item['status']=='done' and list(value['table']['rows'][0].values())==[expected])
   elif turn==15:match(item,item['status']=='clarify' and item['reason']=='no_pending_choice' and item['sql']==0 and item['model_transports']==0)
   elif turn==16:match(item,item['status']=='clarify' and item['reason']=='last_reference_ambiguous' and item['sql']==0)
   elif turn==17:
    item['guard_verified']=item['status']=='unsupported' and item['reason']=='response_relationship_unverified' and item['sql']==0
    item['result']='BLOCKED' if item['guard_verified'] else 'FAIL';save()
    if not item['guard_verified']:raise RuntimeError('ANSWERED_METRIC_SUBSTITUTED')
 report['result']='OWNER_CHAIN_COMPLETE_NO_FAIL_ANSWERED_BLOCKED'

def union_match(value,item):
 spec=snapshot.sources['opportunity'];info=spec['option_values']['StatusCode'];alias=spec['semantic']['status_aliases']['باز']
 assert info['status']=='observed_metadata_unambiguous' and alias['column']=='StatusCode'
 codes=sorted(set(alias['values'])|{o['value'] for o in info['values'] if o['label']=='برنده'})
 shapes=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   d=json.loads(line)
   if d.get('trace_id')==item['trace_id'] and d.get('event')=='native_sql_send':shapes.append(d['sql_template'])
 assert len(shapes)==1
 sys.path.insert(0,str(ROOT.parent));from reference_order import opportunity_order
 order=opportunity_order(shapes[0],item['question_template'])
 rows=ref('union_independent','SELECT TOP 10 OpportunityId,CreatedOn FROM dbo.OpportunityBase WHERE '+' OR '.join('StatusCode=?' for _ in codes)+' ORDER BY '+order,codes)
 match(item,row_ids(value,'opportunity')==[str(r['OpportunityId']).lower() for r in rows] and 'باز یا برنده' in value['answer'])

def variants():
 global variant
 groups=(('owner_first',('مالک تیکت اولی کیست؟','مسئول اولین تیکت چه کسی است؟','مالک تکیت اولی کیه؟','مالکش کیست؟')),
 ('reply_first',('چه جوابی به تیکت اولی بدهم؟','برای اولین تیکت پاسخ پیشنهاد کن','چه پاسخی به تکیت اولی بدهم؟','چی جوابشو بدم؟')),
 ('concept',('فرصت برنده یعنی چی','منظور از فرصت برنده چیست؟','فرصت برنده یعین چی؟','معنی فرصت برنده چیست؟')),
 ('status_union',('فرصت های باز و برنده را لیست کن','فهرست فرصت‌های برنده یا باز را نشان بده','فرصت های باز و برنده را لیستت کن','فرصت های باز یا برنده را لیست کن')),
 ('capabilities',('از چه جدول هایی میتونم سوال بپرسم؟','چه اطلاعاتی را پشتیبانی می‌کنی؟','از چه جدول هایی میتونم سوال بپرسمم؟','چه چیزهایی را میتوانم از این دستیار بپرسم؟')))
 for stream in (False,True):
  variant='seed';sid,identifier=open_seed(stream)
  if identifier is None:raise RuntimeError('NO_RECORD_FOR_VARIANTS')
  for label,forms in groups:
   for index,question in enumerate(forms):
    variant='original' if index==0 else 'alternative-'+str(index)
    value,item=ask(label,question,stream,sid)
    if label=='owner_first':
     rows=ref('owner_display','SELECT TOP 2 OwnerIdName FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[identifier])
     match(item,row_ids(value)==[identifier] and value['table']['rows'][0].get('OwnerIdName')==rows[0]['OwnerIdName'])
    elif label=='reply_first':writer_match(value,item,identifier)
    elif label=='status_union':union_match(value,item)
    else:match(item,item['sql']==0 and value['meta'].get('response_source')==('catalog_concept' if label=='concept' else 'catalog_capabilities'))
 report['result']='ORIGINAL_PLUS_THREE_VARIANTS_NORMAL_SSE_COMPLETE'

try:
 if a.phase=='handoff':
  report['plan'].update(max_http=5,max_provider_transports=9,max_native_delta=44,including_reference_preflight=True,no_retry=True)
  variant='original';sid=None;identifier=None
  questions=['تیکت‌های باز','اولی چیه؟','اولی را توضیح بده','برای درست کردنش در داینامیکس چیکار کنم؟','چقدر طول می‌کشه؟']
  for turn,question in enumerate(questions,1):
   value,item=ask('handoff_'+str(turn),question,False,sid);sid=value['session_id']
   if turn==1:
    expected=ref('handoff_open_order','SELECT TOP 10 IncidentId,CreatedOn FROM dbo.Incident WHERE StateCode=? ORDER BY CreatedOn DESC,IncidentId DESC',[open_code()])
    match(item,bool(expected) and row_ids(value)==[str(x['IncidentId']).lower() for x in expected]);identifier=str(expected[0]['IncidentId']).lower()
   elif turn in (2,3):
    actual=ref('handoff_selected_record','SELECT TOP 2 IncidentId,Title,Description FROM dbo.Incident WHERE IncidentId=? ORDER BY IncidentId',[identifier])
    product=(value.get('table') or {}).get('rows',[])
    same=bool(len(actual)==len(product)==1 and row_ids(value)==[identifier] and all(product[0].get(k)==actual[0].get(k) for k in ('Title','Description')))
    match(item,same)
   else:
    writer_match(value,item,identifier)
    answer=value.get('answer','')
    item['sections']={label:bool(re.search(pattern,answer)) for label,pattern in [('facts','واقعیت|ثبت.شده'),('interpretation','برداشت|تحلیل|احتمال|فرض'),('proposal','پیشنهاد|قدم|گام|اقدام')]}
    item['source_references_present']=bool(value.get('sources'));item['record_id_stable']=row_ids(value)==[identifier]
    match(item,all(item['sections'].values()) and item['source_references_present'] and item['record_id_stable'])
  report['result']='READY_FOR_OWNER_DIAGNOSTIC_TEST_NOT_FINAL_ACCEPTANCE'
 elif a.phase=='guidance':
  report['plan'].update(max_http=3,max_provider_transports=5,max_native_delta=32)
  variant='seed';sid,identifier=open_seed(False)
  if not identifier:raise RuntimeError('NO_CURRENT_RECORD')
  variant='original';value,item=ask('grounded_guidance','برای درست کردنش در داینامیکس باید چیکار کنم؟',False,sid)
  writer_match(value,item,identifier)
  report['result']='GROQ_GUIDANCE_COMPLETE_HISTORICAL_JSON_FAILURE_RETAINED'
 elif a.phase=='probe':
  report['plan'].update(max_http=2,max_provider_transports=2,max_native_delta=2)
  first,item=ask('groq_contract_seed','تیکت های باز رو لیست کن');match(item,bool(row_ids(first)))
  value,item=ask('groq_last_contract','اخریش چی بود؟؟',True,first['session_id'],expect=None)
  match(item,item['status']=='clarify' and item['reason']=='last_reference_ambiguous' and item['sql']==0)
  report['result']='CURRENT_GROQ_CONTRACT_COMPATIBLE_HISTORICAL_400_NOT_REPRODUCED'
 elif a.phase=='chain':chain()
 else:variants()
except Exception as exc:
 code=str(exc);report.update(result='STOPPED',stop_code=code if re.fullmatch('[A-Z_]{1,90}',code) else type(exc).__name__)
finally:
 save();http.close();client.close()
 print(json.dumps(dict(result=report.get('result'),stop_code=report.get('stop_code'),http=report['http'],cases=len(report['cases']))),flush=True)

