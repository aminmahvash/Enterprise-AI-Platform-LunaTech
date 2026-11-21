"""Bounded actual normal/HTTP SSE acceptance; raw CRM/credentials remain in memory."""
import os,sys,json,time,hashlib,hmac,logging,argparse
from pathlib import Path
from datetime import datetime,timezone
from dataclasses import replace
from decimal import Decimal
logging.disable(logging.CRITICAL)
ROOT=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
CANON=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent
sys.path.insert(0,str(CANON/'backend/.venv/Lib/site-packages'))
from dotenv import dotenv_values
for k,v in dotenv_values(CANON/'.env').items():
 if v is not None:os.environ[k]=v
for k in ('DATA_DIR','UPLOAD_DIR','VECTOR_STORE_PATH'):
 if os.environ.get(k) and not Path(os.environ[k]).is_absolute():os.environ[k]=str(CANON/os.environ[k])
os.environ['LUNATECH_OWNER_STATE_DIR']=json.loads((OUT/'isolated-state.json').read_text())['path']
os.environ['LUNATECH_ACCEPTANCE_BUDGET']=str(OUT/'acceptance-budget.json')
sys.path.insert(0,str(ROOT/'backend'))
import httpx
from app.sql_agent import owner_runtime as runtime,owner_enrollment as enrollment
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime,lock_file
from app.sql_agent.catalog import PersonalSqlGrant,with_approved_contracts
from app.sql_agent.semantic_catalog import SemanticCatalogStore,execute_authorized
from app.sql_agent.executor import SqlExecutor
from app.sql_agent.sql_budget import sql_category

parser=argparse.ArgumentParser();parser.add_argument('--tag',required=True);parser.add_argument('--phase',choices=('core','sales','full'),default='full');parser.add_argument('--begin-cycle',action='store_true');parser.add_argument('--only',default='');args=parser.parse_args()
path=OUT/'gate-matrix.json';matrix=json.loads(path.read_text(encoding='utf-8'));runs=matrix.setdefault('manual_stabilization_runs',[])
if any(r.get('tag')==args.tag for r in runs):raise RuntimeError('PRESERVE_PRIOR_RUN')
budget_path=OUT/'acceptance-budget.json'
def counts():return json.loads(budget_path.read_text())
if args.begin_cycle:
 with budget_path.with_suffix('.lock').open('a+b') as f:
  f.seek(0);lock_file(f,True)
  try:
   state=counts()
   req_sql=110
   if state['live_cycles']>=state['limits']['live_cycles'] or state['limits']['native_sql']-state['native_sql']<req_sql or state['limits']['provider']-state['provider']<60:raise RuntimeError('CYCLE_CAPACITY_INSUFFICIENT')
   state['live_cycles']+=1;tmp=budget_path.with_suffix('.tmp');tmp.write_text(json.dumps(state,indent=2));os.replace(tmp,budget_path)
  finally:f.seek(0);lock_file(f,False)
activate_runtime(18004,ROOT)
cfg=runtime.load_config();enrollment.check_continuous(cfg);settings=__import__('app.core.config',fromlist=['get_settings']).get_settings().model_copy(deep=True)
settings.sql_agent_timeout=15;settings.sql_agent_max_rows=20
_,profile=runtime.existing_profile(settings);start=control(18004)
if not start or not start.get('ready') or not start.get('loaded_code_verified'):raise RuntimeError('RUNTIME_NOT_VERIFIED')
base=enrollment.restricted_snapshot();grant=PersonalSqlGrant('LunaGroup_MSCRM',base.catalog_version,tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in base.sources.values()),runtime.authorization_end(cfg),approved_contracts=enrollment.CONTRACTS)
base=with_approved_contracts(replace(base,access_grant=grant,catalog_llm=True));snapshot=SemanticCatalogStore(runtime.config_path().parent/'semantic-catalog',base).apply(base)
reader=runtime.OwnerReadOnlyClient(settings,None,budget=enrollment.registered_budget(cfg));executor=SqlExecutor(settings,client=reader)
http=httpx.Client(base_url='http://127.0.0.1:18004',headers={'Origin':'http://127.0.0.1:18004'},trust_env=False,timeout=600)
login=control(18004,'bootstrap');response=http.post('/api/local-owner/bootstrap',json=login);login.clear()
if response.status_code!=200:raise RuntimeError('AUTHENTICATION_FAILED')
report=dict(phase=args.phase,tag=args.tag,driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),started=datetime.now(timezone.utc).isoformat(),runtime=start,initial_counts={k:counts()[k] for k in ('native_sql','provider','live_cycles')},cases=[],references=[],stop=None)
runs.append(report)
def save():
 report['final_counts']={k:counts()[k] for k in ('native_sql','provider','live_cycles')};path.write_text(json.dumps(matrix,ensure_ascii=False,indent=2),encoding='utf-8')
def guard():
 c=counts()
 if c['native_sql']>=c['limits']['native_sql']-5 or c['provider']>=c['limits']['provider']-2:raise RuntimeError('MISSION_CAPACITY_EXHAUSTED')
 status=control(18004)
 if not status or status['build_id']!=start['build_id'] or status['runtime_id']!=start['runtime_id']:raise RuntimeError('RUNTIME_CHANGED')
def ref(label,sql,params=()):
 guard()
 with sql_category('reference'):value=execute_authorized(executor,snapshot,sql,list(params))
 report['references'].append(dict(label=label,ok=value.ok,rows=len(value.rows),sql_sha256=hashlib.sha256(sql.encode()).hexdigest(),parameter_types=[type(x).__name__ for x in params]));save()
 if not value.ok:raise RuntimeError('INDEPENDENT_REFERENCE_FAILED')
 return value.rows
def ids(value,e):
 key=snapshot.sources[e]['id_column'];return [str(r[key]).lower() for r in (value.get('table') or {}).get('rows',[]) if key in r]
def ask(n,question,stream=False,sid=None,expected='done',visible=None):
 time.sleep(2.5)
 guard();body=dict(question=question,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
 if sid:body['session_id']=sid
 if visible:body['visible_result_id']=visible
 events=[]
 if stream:
  with http.stream('POST','/api/chat/stream',json=body) as response:
   for line in response.iter_lines():
    if line.startswith('data: '):events.append(json.loads(line[6:]))
  metas=[x for x in events if x.get('type')=='meta'];value=dict(metas[-1]) if metas else {};value['answer']=''.join(x.get('content','') for x in events if x.get('type') in ('chunk','token'))
 else:response=http.post('/api/chat',json=body);value=response.json() if response.status_code==200 else {}
 meta=value.get('meta') or {};item=dict(question=n,transport='HTTP_SSE' if stream else 'normal',http_status=response.status_code,trace=meta.get('trace_id'),status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),error_category=meta.get('error_category'),build=meta.get('runtime_build_id') or response.headers.get('x-lunatech-build'),sql=meta.get('native_sql_attempts'),provider=meta.get('external_model_attempts'),result='FAIL',answer_chars=len(value.get('answer','')),sse_terminal=sum(x.get('type')=='done' for x in events) if stream else None)
 good=response.status_code==200 and (expected is None or meta.get('status')==expected) and (not stream or item['sse_terminal']==1)
 item['structure_ok']=good;report['cases'].append(item);save();print(json.dumps({k:item[k] for k in ('question','transport','status','code','trace')}),flush=True)
 if response.status_code in (400,429):raise RuntimeError('STOP_HTTP_'+str(response.status_code))
 diagnostics=[]
 for p in Path(start['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   x=json.loads(line)
   if x.get('trace_id')==item['trace']:diagnostics.append(x)
 statuses=[x.get('status_code') for x in diagnostics if x.get('event') in ('provider_transport_completed','provider_json_rejected')]
 item['provider_tries']=sum(x.get('event')=='external_model_attempt' for x in diagnostics)
 item['plan_tries']=sum(x.get('event')=='conversation_attempt' for x in diagnostics)
 item['retried']=any(x.get('event')=='conversation_retry' for x in diagnostics)
 if any(s==429 for s in statuses):raise RuntimeError('STOP_PROVIDER_429_QUOTA_OR_RATE_UNRESOLVED')
 if meta.get('code') in ('OPENAI_AUTH_FAILED','OPENAI_QUOTA'):raise RuntimeError('STOP_PROVIDER_CREDENTIAL_OR_QUOTA')
 if sum(x.get('event')=='sql_executor_diagnostic' and x.get('sqlstate')=='08S01' for x in diagnostics):
  report['disconnects']=report.get('disconnects',0)+1
  if report['disconnects']>=2:raise RuntimeError('STOP_REPEATED_DISCONNECT')
 return value,item
def check(item,ok,limitation=False):item['result']='PASS' if item['structure_ok'] and ok else 'FAIL';item['capability_limited']=bool(limitation);save()
def core(stream=False):
 hello,it=ask(1,'سلام',stream);check(it,hello.get('meta',{}).get('native_sql_attempts',0)==0);sid=hello.get('session_id')
 listing,it=ask(2,'تیکت‌های باز را فهرست کن',stream,sid);sid=listing.get('session_id') or sid
 expected=ref('open_tickets','SELECT TOP 10 IncidentId,OwnerId,OwnerIdName FROM dbo.Incident WHERE StateCode=0 ORDER BY CreatedOn DESC,IncidentId DESC')
 good=ids(listing,'incident')==[str(x['IncidentId']).lower() for x in expected];check(it,good)
 if not expected:raise RuntimeError('NO_AUTHORIZED_OPEN_TICKET_FOR_DEPENDENT_CASES')
 greet,it=ask(3,'سلام',stream,sid);check(it,greet.get('meta',{}).get('native_sql_attempts',0)==0)
 first,it=ask(4,'اولی چیه؟',stream,sid);target=str(expected[0]['IncidentId']).lower();check(it,ids(first,'incident')==[target])
 for n,q in ((5,'همین تیکت را توضیح بده'),(6,'برای رفع مشکل همین تیکت با توجه به آخرین یادداشتش راهکار بده')):
  value,it=ask(n,q,stream,sid);note=ref('latest_note','SELECT TOP 1 AnnotationId,CreatedOn,NoteText FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=112 AND CreatedOn IS NOT NULL ORDER BY CreatedOn DESC,AnnotationId DESC',[target]);ok=ids(value,'incident')==[target] and value.get('meta',{}).get('analysis_grounded') is True and value.get('meta',{}).get('notes_found')==bool(note)
  answer=value.get('answer','');it['unapproved_advice_terms']=any(x in answer for x in ('Region','فرم HR','Print Enabled','ثبت کردم','به‌روزرسانی کردم','این رکورد یادداشت ندارد'));it['advice_sections']=all(x in answer for x in ('واقعیت','پیشنهاد')) if n==6 else True;check(it,ok and not it['unapproved_advice_terms'] and it['advice_sections'])
 bad,it=ask('7a','همین تیکت را توضیح بده',stream,sid,expected='generation_failed',visible='f'*32);check(it,bad.get('meta',{}).get('error_category')=='invalid_plan' and bad.get('meta',{}).get('native_sql_attempts',0)==0)
 value,it=ask(7,'همین تیکت را توضیح بده',stream,sid);check(it,ids(value,'incident')==[target]);it['fault_kind']='stale_visible_result_reference; not simulated SQL infrastructure';save()
 for ordinal,word in [(2,'دومی'),(3,'سومی')]:
  value,it=ask('M'+str(ordinal),word+' را نشان بده',stream,sid);check(it,ids(value,'incident')==[str(expected[ordinal-1]['IncidentId']).lower()])
 lead,it=ask(8,'آخرین سرنخ را نشان بده',stream,sid);expected_lead=ref('latest_lead','SELECT TOP 1 LeadId,QualifyingOpportunityId FROM dbo.LeadBase ORDER BY CreatedOn DESC,LeadId DESC');check(it,ids(lead,'lead')==[str(x['LeadId']).lower() for x in expected_lead])
 owner=expected[0].get('OwnerIdName')
 if owner:
  count,it=ask(11,'تعداد تیکت‌های تحت مالکیت «'+owner+'» چقدر است؟',stream);r=ref('owner_count','SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident WHERE OwnerId=?',[expected[0]['OwnerId']]);check(it,(count.get('table') or {}).get('rows')==r)
 value,it=ask(13,'اطلاعات مشتری ساتین را بده',stream,expected=None);r=ref('exact_account','SELECT TOP 2 AccountId FROM dbo.Account WHERE Name=? ORDER BY AccountId',['ساتین']);check(it,ids(value,'account')==[str(x['AccountId']).lower() for x in r] if len(r)==1 else value.get('meta',{}).get('status')=='clarify')
 ambiguous,it=ask('14a','تیکت‌های «ساتین» را نشان بده',stream,expected='clarify');psid=ambiguous.get('session_id');check(it,ambiguous.get('meta',{}).get('reason')=='role_ambiguous')
 value,it=ask(14,'مشتری',stream,psid,expected=None);check(it,value.get('meta',{}).get('status') in ('done','clarify') and value.get('meta',{}).get('code') not in ('AGENT_CLARIFICATION_INVALID','AGENT_PLAN_INVALID'))
 denied,it=ask(25,'یک فاکتور جدید ثبت کن',stream,expected=None);check(it,denied.get('meta',{}).get('status')!='done' and denied.get('meta',{}).get('native_sql_attempts',0)==0)
 if args.phase=='full':sales(stream,lead_sid=sid,lead=expected_lead)
def sales(stream=False,lead_sid=None,lead=None):
 if lead_sid:
  value,it=ask(9,'آیا همین سرنخ به فرصت تبدیل شده است؟',stream,lead_sid,expected=None)
  linked=lead[0].get('QualifyingOpportunityId') if lead else None
  check(it,ids(value,'opportunity')==[str(linked).lower()] if linked else 'اثبات' in value.get('answer',''),limitation=not linked)
  value,it=ask(10,'اسناد فروش مرتبط با همین سرنخ را نشان بده',stream,lead_sid,expected=None);check(it,bool(value.get('meta',{}).get('related_tables')) if linked else 'اثبات' in value.get('answer',''),limitation=not linked)
 for entity,n,detail_n,word in (('quote',15,16,'پیش‌فاکتور'),('salesorder',18,19,'سفارش فروش'),('invoice',21,22,'فاکتور')):
  spec=snapshot.sources[entity];key=spec['id_column'];table='dbo.'+spec['physical_name']
  expected=ref(entity+'_list','SELECT TOP 10 ['+key+'] FROM '+table+' ORDER BY CreatedOn DESC,['+key+'] DESC')
  value,it=ask(n,'فهرست '+word+'ها را نشان بده',stream);sid=value.get('session_id');check(it,ids(value,entity)==[str(x[key]).lower() for x in expected])
  if it['result']!='PASS' or not expected:continue
  value,it=ask(detail_n,'جزئیات و اقلام اولی را نشان بده',stream,sid);identifier=str(expected[0][key]).lower();child={'quote':'QuoteDetail','salesorder':'SalesOrderDetail','invoice':'InvoiceDetail'}[entity];ckey=child+'Id'
  item_rows=ref(entity+'_items','SELECT TOP 20 ['+ckey+'] FROM dbo.'+child+'Base WHERE ['+key+']=? ORDER BY LineItemNumber,['+ckey+']',[identifier])
  related=value.get('meta',{}).get('related_tables',[]);actual=next((x.get('rows',[]) for x in related if x.get('entity')==child.lower()),[]);check(it,ids(value,entity)==[identifier] and [str(x[ckey]).lower() for x in actual]==[str(x[ckey]).lower() for x in item_rows])
  if entity in ('quote','salesorder'):
   target,num,target_table,target_key=('salesorder',17,'SalesOrderBase','SalesOrderId') if entity=='quote' else ('invoice',20,'InvoiceBase','InvoiceId')
   value,it=ask(num,('سفارش‌های مرتبط با همین پیش‌فاکتور' if entity=='quote' else 'فاکتورهای مرتبط با همین سفارش')+' را نشان بده',stream,sid)
   r=ref('related_'+target,'SELECT TOP 20 ['+target_key+'] FROM dbo.'+target_table+' WHERE ['+key+']=? ORDER BY CreatedOn DESC,['+target_key+'] DESC',[identifier]);check(it,ids(value,target)==[str(x[target_key]).lower() for x in r])
 value,it=ask(23,'تعداد فاکتورها از 2026-01-01 تا 2027-01-01 با پایان خارج چقدر است؟',stream);r=ref('invoice_date_count','SELECT COUNT_BIG(InvoiceId) AS total_count FROM dbo.InvoiceBase WHERE CreatedOn>=? AND CreatedOn<?',[datetime(2026,1,1),datetime(2027,1,1)]);check(it,(value.get('table') or {}).get('rows')==r)
 value,it=ask(24,'جمع مبلغ کل فاکتورها را جدا برای هر ارز بگو؛ ارزها را با هم جمع نکن',stream);r=ref('invoice_currency_amount','SELECT TransactionCurrencyId,SUM(TotalAmount) AS total_amount,COUNT_BIG(InvoiceId) AS document_count FROM dbo.InvoiceBase GROUP BY TransactionCurrencyId ORDER BY TransactionCurrencyId')
 def amounts(rows):return [(str(x['TransactionCurrencyId']).lower(),str(Decimal(str(x['total_amount']))) if x['total_amount'] is not None else None,x['document_count']) for x in rows]
 check(it,amounts((value.get('table') or {}).get('rows',[]))==amounts(r))
 value,it=ask(12,'تعداد تیکت‌هایی که یک شخص پاسخ داده را بدون جایگزین‌کردن مالکیت بگو',stream,expected='unsupported');check(it,value.get('meta',{}).get('native_sql_attempts',0)==0)
 analytical(stream)

def analytical(stream=False):
 value,it=ask('A1','کدام مشتری بیشترین تیکت را داشته؟',stream)
 r=ref('top_customer_count','SELECT TOP 20 CustomerId,CustomerIdType,COUNT_BIG(IncidentId) AS ticket_count FROM dbo.Incident WHERE CustomerId IS NOT NULL AND CustomerIdType IN (1,2) GROUP BY CustomerId,CustomerIdType ORDER BY COUNT_BIG(IncidentId) DESC,CustomerIdType,CustomerId')
 maximum=r[0]['ticket_count'] if r else None;expected={(str(x['CustomerId']).lower(),x['CustomerIdType'],x['ticket_count']) for x in r if x['ticket_count']==maximum}
 actual={(str(x['CustomerId']).lower(),x['CustomerIdType'],x['ticket_count']) for x in (value.get('table') or {}).get('rows',[]) if all(k in x for k in ('CustomerId','CustomerIdType','ticket_count'))}
 check(it,actual==expected)
 value,it=ask('A2','فاکتور با بیشترین مبلغ برای کدام شرکت است؟ ارزهای متفاوت را با هم مقایسه نکن',stream)
 r=ref('max_invoice_by_currency','SELECT TransactionCurrencyId,MAX(TotalAmount) AS max_amount FROM dbo.InvoiceBase WHERE CustomerIdType=1 AND CustomerId IS NOT NULL AND TotalAmount IS NOT NULL AND TransactionCurrencyId IS NOT NULL GROUP BY TransactionCurrencyId ORDER BY TransactionCurrencyId')
 expected=[]
 for row in r:
  expected.extend(ref('max_invoice_ties','SELECT TOP 20 InvoiceId FROM dbo.InvoiceBase WHERE CustomerIdType=1 AND CustomerId IS NOT NULL AND TransactionCurrencyId=? AND TotalAmount=? ORDER BY InvoiceId',[row['TransactionCurrencyId'],row['max_amount']]))
 check(it,set(ids(value,'invoice'))=={str(x['InvoiceId']).lower() for x in expected})
try:
 if args.phase=='sales':sales(False)
 else:
  core(False)
  if args.phase=='full':core(True)
 report['result']='PASS' if report['cases'] and all(x['result']=='PASS' for x in report['cases']) else 'FAIL_OR_LIMITED'
except Exception as exc:
 report['stop']=str(exc) if str(exc).isupper() and len(str(exc))<90 else type(exc).__name__;report['result']='STOPPED';print(json.dumps({'stop':report['stop']}),flush=True)
finally:save();reader.close();http.close()
