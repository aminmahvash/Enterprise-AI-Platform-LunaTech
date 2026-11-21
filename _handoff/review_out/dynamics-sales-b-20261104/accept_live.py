"""Actual owner HTTP and independent reader references; no raw CRM/secret persistence."""
import sys,os,pathlib,json,logging,time,uuid,hmac,hashlib,re
from datetime import datetime,timezone
logging.disable(logging.CRITICAL)
sys.stdout.reconfigure(encoding='utf-8')
ROOT=pathlib.Path('C:/Lunatech/review_out/dynamics-dialogue-stage2-20261103/worktree');CANON=pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech');OUT=pathlib.Path(__file__).parent
sys.path.insert(0,str(ROOT/'backend'))
from dotenv import dotenv_values
for k,v in dotenv_values(CANON/'.env').items():
 if v is not None:os.environ[k]=v
os.environ['LUNATECH_OWNER_STATE_DIR']=json.loads((OUT/'isolated-state.json').read_text())['path']
os.environ['LUNATECH_ACCEPTANCE_BUDGET']=str(OUT/'acceptance-budget.json')
from app.core.config import get_settings
settings=get_settings()
for field in ('data_dir','upload_dir','vector_store_path'):
 value=pathlib.Path(getattr(settings,field));setattr(settings,field,str(value if value.is_absolute() else CANON/value))
from app.sql_agent import owner_runtime as runtime,owner_enrollment as enrollment
from app.sql_agent.owner_local_control import control
from app.sql_agent.acceptance_budget import activate_runtime
import httpx
phase=sys.argv[1];cycle=int(sys.argv[2]);transport=sys.argv[3] if len(sys.argv)>3 else 'normal'
path=OUT/f'live-cycle{cycle}-{phase}-{transport}.json'
if path.exists():raise SystemExit('PRESERVE_EXISTING_EVIDENCE')
config=runtime.load_config();enrollment.check_continuous(config);activate_runtime(18004,ROOT)
status=control(18004)
if not status or not status.get('ready'):raise SystemExit('ISOLATED_RUNTIME_NOT_READY')
client=runtime.OwnerReadOnlyClient(settings,None,budget=enrollment.registered_budget(config),actor='reference')
http=httpx.Client(base_url='http://127.0.0.1:18004',headers={'Origin':'http://127.0.0.1:18004'},timeout=65,trust_env=False)
bootstrap=control(18004,'bootstrap');response=http.post('/api/local-owner/bootstrap',json={'bootstrap':bootstrap['bootstrap']});bootstrap.clear()
if response.status_code!=200:raise SystemExit('OWNER_BOOTSTRAP_FAILED')
info=http.get('/api/local-pilot').json();selected=dict(provider_mode=info['provider'],model=info['model'],connection_id=info['profile_id'],date_filter='all')
report=dict(phase=phase,cycle=cycle,transport=transport,status='RUNNING',runtime={k:status.get(k) for k in ['pid','build_id','runtime_id','loaded_code_verified','frontend_hash']},cases=[],references=[],budget_start=json.loads((OUT/'acceptance-budget.json').read_text())['native_sql'])
current=None
class StopLive(Exception):pass
def save():
 report['budget_end']={k:v for k,v in json.loads((OUT/'acceptance-budget.json').read_text()).items() if k in ['native_sql','provider','live_cycles']}
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
def uid(v):return str(uuid.UUID(str(v)))
def pseudo(v,kind):return hmac.new(config['trace_key'].encode(),(kind+':'+str(v)).encode(),hashlib.sha256).hexdigest()[:12]
def ref(label,sql,params=(),limit=20):
 try:r=client.exec_readonly(sql,list(params),max_rows=limit,timeout=15)
 except Exception as e:
  report['references'].append(dict(label=label,status='FAIL',category=getattr(e,'error_category','sql_error')));save();raise StopLive('REFERENCE_FAILED')
 report['references'].append(dict(label=label,status='PASS',rows=len(r['rows']),truncated=r['truncated']));save();return r['rows']
def transport_status(trace):
 found=[]
 folder=runtime.config_path().parent/'trace-18004'
 for p in folder.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   r=json.loads(line)
   if r.get('trace_id')==trace and r.get('event')=='provider_transport_completed':found.append(r.get('status_code'))
 return found
def ask(n,q,sid=None,expect='done',label=None):
 global current
 time.sleep(1)
 payload=dict(selected,question=q)
 if sid:payload['session_id']=sid
 started=time.monotonic();events=[]
 if transport=='sse':
  with http.stream('POST','/api/chat/stream',json=payload) as response:
   for line in response.iter_lines():
    if line.startswith('data: '):events.append(json.loads(line[6:]))
  value=next((x for x in events if x.get('type')=='meta'),{})
  value={**value,'answer':''.join(x.get('content','') for x in events if x.get('type') in ('token','chunk'))}
 else:
  response=http.post('/api/chat',json=payload)
  value=response.json() if response.status_code==200 else {}
 meta=value.get('meta',{});codes=transport_status(meta.get('trace_id'))
 current=dict(question_id=n,label=label or f'G{n:02}',status='FAIL',backend_status=meta.get('status'),reason=meta.get('reason'),code=meta.get('code'),error_category=meta.get('error_category'),trace_id=meta.get('trace_id'),http_status=response.status_code,provider_statuses=codes,sql=meta.get('native_sql_attempts'),provider=meta.get('external_model_attempts'),elapsed_ms=round((time.monotonic()-started)*1000),checks={},row_fingerprints=[pseudo(uid(v),'record_source') for row in (value.get('table') or {}).get('rows',[]) for k,v in row.items() if k in ['IncidentId','LeadId','OpportunityId','QuoteId','SalesOrderId','InvoiceId','AccountId'] and v])
 report['cases'].append(current);save()
 if response.status_code in (400,429) or any(c in (400,429) for c in codes):raise StopLive('PROVIDER_OR_HTTP_400_429')
 if response.status_code!=200 or meta.get('status') not in ([expect] if isinstance(expect,str) else expect):raise StopLive('UNEXPECTED_RESULT_STATUS')
 if transport=='sse' and (sum(x.get('type')=='done' for x in events)!=1 or next(x for x in events if x.get('type')=='done').get('status')!=meta.get('status')):raise StopLive('SSE_TERMINAL_INVALID')
 return value
def check(**checks):
 current['checks'].update(checks);current['status']='PASS' if all(current['checks'].values()) else 'FAIL';save()
 if current['status']=='FAIL':raise StopLive('INDEPENDENT_EXPECTATION_FAILED')
def ids(value,key):return [uid(r[key]) for r in value['table']['rows']]
def core():
 r=ask(1,'سلام');sid=r['session_id'];check(sql_zero=r['meta'].get('native_sql_attempts')==0,public=r['meta'].get('source_type')=='general_chat')
 expected=ref('open_incidents',"SELECT TOP 10 IncidentId,OwnerId,OwnerIdName,CustomerId,CustomerIdType FROM dbo.Incident WHERE StateCode=0 ORDER BY CreatedOn DESC,IncidentId DESC")
 r=ask(2,'تیکت‌های باز را نشان بده',sid);check(exact_ids=ids(r,'IncidentId')==[uid(x['IncidentId']) for x in expected],executed=r['meta'].get('query_executed') is True)
 if not expected:raise StopLive('NO_AUTHORIZED_TICKET_PRECONDITION')
 r=ask(3,'سلام، حالت چطوره؟',sid);check(sql_zero=r['meta'].get('native_sql_attempts')==0)
 r=ask(4,'اولی چیه؟',sid);anchor=uid(expected[0]['IncidentId']);check(same_id=ids(r,'IncidentId')==[anchor])
 note=ref('latest_note','SELECT TOP 1 AnnotationId,CreatedOn,NoteText FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? ORDER BY CreatedOn DESC,AnnotationId DESC',[anchor,112],1)
 witness=json.dumps({k:note[0].get(k) for k in ('AnnotationId','CreatedOn','NoteText')} if note else None,sort_keys=True,default=str,ensure_ascii=False)
 for n,q in [(5,'توضیح بده'),(6,'برای درست کردن همین تیکت در داینامیکس چه کاری پیشنهاد می‌کنی؟')]:
  r=ask(n,q,sid);text=r.get('answer','')
  check(same_id=ids(r,'IncidentId')==[anchor],fresh_record=r['meta'].get('source_record_fingerprint')==pseudo(anchor,'record_source'),latest_note=r['meta'].get('source_note_fingerprint')==pseudo(witness,'note_source'),no_unapproved_fields=not re.search(r'(?i)\b(?:Region|HR)\b',text),no_completed_action=not re.search('(?:برای شما|توسط من).{0,25}(?:ثبت شد|تکمیل شد|به.?روزرسانی شد)',text))
 leads=ref('latest_lead','SELECT TOP 1 LeadId FROM dbo.LeadBase ORDER BY CreatedOn DESC,LeadId DESC',limit=1)
 r=ask(8,'حالا آخرین سرنخ را نشان بده',sid);check(explicit_entity=r['meta'].get('entity')=='lead',latest=ids(r,'LeadId')==[uid(leads[0]['LeadId'])])
 owners=[x for x in expected if x.get('OwnerId') and x.get('OwnerIdName')]
 if owners:
  owner=owners[0];identity=ref('owner_identity','SELECT DISTINCT TOP 2 OwnerId FROM dbo.Incident WHERE OwnerIdName=? AND OwnerId IS NOT NULL ORDER BY OwnerId',[owner['OwnerIdName']],2)
  if len(identity)==1:
   count=ref('owner_count','SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident WHERE OwnerId=?',[identity[0]['OwnerId']],1)[0]['total_count']
   r=ask(11,'تعداد تیکت‌های تحت مالکیت «'+owner['OwnerIdName']+'» چند تاست؟');check(count=r['table']['rows']==[{'total_count':count}])
 accounts=ref('exact_satin','SELECT TOP 2 AccountId,Name FROM dbo.Account WHERE Name=? ORDER BY AccountId',['ساتین'],2)
 r=ask(13,'اطلاعات مشتری ساتین را نشان بده',expect=['done','clarify'])
 if len(accounts)==1:check(exact_account=r['meta']['status']=='done' and ids(r,'AccountId')==[uid(accounts[0]['AccountId'])])
 else:check(correct_nonunique_or_absent=r['meta']['status']=='clarify',no_fabricated_rows=not r.get('table'))
 chosen=ref('pending_account','SELECT TOP 1 AccountId,Name FROM dbo.Account WHERE Name IS NOT NULL ORDER BY AccountId',limit=1)
 name=chosen[0]['Name'];r=ask(14,'درباره «'+name+'» اطلاعات بده؛ نقش این نام را هنوز مشخص نکرده‌ام.',expect='clarify',label='G14-precondition')
 check(pending_role=r['meta'].get('reason')=='role_ambiguous');pending_sid=r['session_id']
 r=ask(14,'مشتری',pending_sid);check(completed=ids(r,'AccountId')==[uid(chosen[0]['AccountId'])])
try:
 state=json.loads((OUT/'acceptance-budget.json').read_text())
 if phase=='core':
  if state['live_cycles']!=cycle-1:raise StopLive('LIVE_CYCLE_MISMATCH')
  state['live_cycles']=cycle;state['entries'].append(dict(kind='live_cycle',ordinal=cycle,stage='core-start',utc=datetime.now(timezone.utc).isoformat()));(OUT/'acceptance-budget.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
 if phase=='core':core()
 else:raise StopLive('PHASE_NOT_IMPLEMENTED')
 report['status']='PASS'
except StopLive as exc:report['status']='FAIL';report['stop_code']=str(exc)
except Exception as exc:report['status']='FAIL';report['stop_code']='HARNESS_EXCEPTION';report['error_type']=type(exc).__name__
finally:
 client.close();http.close();save();print(json.dumps({'path':str(path),'status':report['status'],'stop_code':report.get('stop_code'),'cases':[{k:c.get(k) for k in ('question_id','status','backend_status','code','reason','trace_id')} for c in report['cases']],'budget':report['budget_end']},ensure_ascii=False))
