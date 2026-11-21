
import sys,os,runpy,subprocess
from pathlib import Path
from unittest.mock import patch

ROOT=Path.cwd()
QBANK=ROOT.parent.parent/'dynamics-text2sql-20261110/qbank'
LAUNCHER=ROOT.parent.parent/'dynamics-sales-b-20261104/launch_b.py'

def configured_child(mode):
    run=subprocess.run
    def harness(command, **kwargs):
        assert Path(command[2]).name=='run_owner_pilot.py'
        return run(command[:2]+[str(Path(__file__).resolve()),'child',mode],**kwargs)
    os.environ.update(GEMINI_KEY_FROM_ENV='true', UNIFIED_CHAT_ENABLED='true',
                      TEXT2SQL_ENABLED='true', OFFLINE_RULES_ENABLED='false',
                      SCHEMA_BUILDER_ENABLED='true', FLUENT_ANSWER_ENABLED='true',
                      DASHBOARD_TAB='false', RESULT_CHART='false')
    sys.argv=[str(LAUNCHER),'start']
    with patch.object(subprocess,'run',harness):
        runpy.run_path(str(LAUNCHER),run_name='__main__')

if sys.argv[1] != 'child':
    sys.path.insert(0,str(ROOT/'backend'))
    configured_child(sys.argv[1])

import json, logging, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from dataclasses import replace
import httpx
sys.path.insert(0,str(ROOT/'backend'))
logging.disable(logging.CRITICAL)
from app.api import ui_info
from app.sql_agent import owner_runtime as runtime, owner_enrollment as enrollment
from app.sql_agent.owner_local_control import control
from app.core.config import get_settings

MODE=sys.argv[2]
TZ=ZoneInfo('Asia/Tehran')
URL='http://127.0.0.1:18004'
FILE=QBANK/f'DELIVERY-FIX-{MODE.upper()}.json'
records=[]
def save(row):
    records.append(row)
    FILE.write_text(json.dumps(records,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
    print(json.dumps(row,ensure_ascii=False,default=str),flush=True)
def settings_ref():
    config=runtime.load_config()
    enrollment.check_continuous(config)
    from app.sql_agent.acceptance_budget import activate_runtime
    activate_runtime(18004,ROOT)
    return runtime.OwnerReadOnlyClient(get_settings(),None,budget=enrollment.registered_budget(config))
def qp(client,token):
    response=client.post('/api/local-owner/bootstrap',json={'bootstrap':token})
    assert response.status_code == 200, response.status_code
    profile=client.get('/api/local-pilot').json()
    return dict(provider_mode=profile['provider'],model=profile['model'],connection_id=profile['profile_id'],date_filter='all')
def ask(client,profile,question,session=None,candidate=None,attempt_limit=None):
    payload={**profile,'question':question}
    if session:
        payload['session_id']=session
    if candidate:
        payload["candidate_id"]=candidate
    max_attempts=attempt_limit or (2 if MODE.startswith('regression-extra-') else 3)
    for attempt in range(max_attempts):
        response=client.post('/api/chat',json=payload)
        value=response.json() if response.status_code==200 else {}
        meta=value.get('meta',{})
        if response.status_code not in (429,503) and meta.get('reason')!='provider_temporary':
            break
        save(dict(question=question,attempt=attempt+1,temporary=True,
                  trace=meta.get('trace_id') or response.headers.get('x-trace-id'),http=response.status_code))
        if attempt+1<max_attempts:
            time.sleep(60)
    return value,{
        'question':question,'trace':meta.get('trace_id') or response.headers.get('x-trace-id'),
        'rid':meta.get('request_id'),'path':meta.get('execution_path'),'reason':meta.get('reason'),
        'http':response.status_code,
        'time':datetime.now(TZ).isoformat(timespec='seconds'),
    }
def ref(reader,sql,args=(),limit=50):
    before=time.monotonic()
    answer=reader.exec_readonly(sql,args,timeout=15,max_rows=limit)['rows']
    return answer, round(time.monotonic()-before,2)
def first_value(rows):
    return next(iter(rows[0].values())) if rows else None
def period(which):
    from app.services.timefilter import _gregorian_to_jalali, _jalali_to_gregorian
    now=datetime.now(TZ)
    start=now.replace(hour=0,minute=0,second=0,microsecond=0)
    if which=='month':
        year,month,_=_gregorian_to_jalali(now.year,now.month,now.day)
        first=_jalali_to_gregorian(year,month,1)
        start=start.replace(year=first.year,month=first.month,day=first.day)
    elif which=='week':
        start-=timedelta(days=(start.weekday()-5)%7)
    return tuple(item.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec='seconds') for item in (start,now))



def wait_cards(client):
    for _ in range(150):
        response=client.get('/api/dashboard/owner',timeout=25)
        response.raise_for_status()
        doc=response.json()
        if doc.get('updated_at') and not doc.get('refreshing'):
            return doc
        time.sleep(1)
    return doc

def one(reader, sql, args):
    rows,elapsed=ref(reader,sql,args,1)
    return first_value(rows),elapsed

def runtime_control(action=None):
    for _ in range(12):
        result=control(18004,action)
        if result:
            return result
        time.sleep(0.5)
    raise RuntimeError('owner_control_unavailable')


from contextlib import closing
from app.sql_agent.temporal_contract import calculate_temporal_bounds

# Independent, narrowly scoped Reader references for the runbook.
A='فعالیت‌های کاربران'
T='ثبت زمان پرونده‌ها'
SOURCES={
 'مخاطبین':('dbo.Contact','ContactId'),
 'تیکت‌ها':('dbo.Incident','IncidentId'),
 'فرصت‌های فروش':('dbo.OpportunityBase','OpportunityId'),
 'فاکتورها':('dbo.InvoiceBase','InvoiceId'),
 'سرنخ‌ها':('dbo.LeadBase','LeadId'),
 'کاربران CRM':('dbo.SystemUser','SystemUserId'),
 A:('dbo.ActivityPointer','ActivityId'),
 T:('dbo.new_CaseTimers','new_CaseTimersId'),
}
def bounds(period, now=None):
 return tuple(v.isoformat(timespec='milliseconds') for v in calculate_temporal_bounds(period,now=now))

def run_count(reader,title,span,now=None):
 table,key=SOURCES[title]
 clause=' AND ActivityTypeCode NOT IN (?,?)' if title==A else ''
 params=bounds(span,now)+((10119,10121) if title==A else ())
 return one(reader,f'SELECT COUNT_BIG([{key}]) AS n FROM {table} WHERE CreatedOn>=? AND CreatedOn<?'+clause,params)

def dashboard(reader, client):
 doc=wait_cards(client)
 assert doc.get('version')==20
 assert doc.get('as_of')
 now=datetime.fromisoformat(doc['as_of'])
 cards={c['title']:c for c in doc['cards']}
 assert set(cards)==set(SOURCES), sorted(cards)
 for title in SOURCES:
  card=cards[title]
  comparison={}
  for field,span in (('today','today'),('month','this_month')):
   expected,seconds=run_count(reader,title,span,now)
   comparison[field]={'answer':card.get(field),'reader':expected,'ref_s':seconds}
  save({'group':'dashboard','item':title,'ok':all(x['answer']==x['reader'] for x in comparison.values()) and not card.get('error'),
        'trace':card['trace'],'data':comparison,'ms':card.get('query_ms',{}),'as_of':doc['as_of']})

def display_rows(value):
 return (value.get('table') or {}).get('rows',[])

def check_zero(reader,client,profile):
 for label, question in (
     ('A2','این ماه کی بیشترین فعالیت را داشته؟'),
     ('R01','تیکت‌های باز چندتاست؟'),
     ('A8','این ماه چند ثبت زمان روی پرونده‌ها داشتیم؟')):
  value,log=ask(client,profile,question)
  table=display_rows(value)
  if label=='A2':
   rows,seconds=ref(reader,'SELECT TOP (5) COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer WHERE CreatedOn>=? AND CreatedOn<? AND ActivityTypeCode NOT IN (?,?) GROUP BY CreatedByName ORDER BY n DESC,CreatedByName',bounds('this_month')+(10119,10121),5)
   expected=[v['n'] for v in rows]
   answer=[v for row in table for v in row.values() if type(v) is int]
  elif label=='R01':
   expected,seconds=one(reader,'SELECT COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE StateCode=0',())
   answer=first_value(table)
  else:
   expected,seconds=run_count(reader,T,'this_month')
   answer=first_value(table)
  save({**log,'group':'chat','item':label,'answer':answer,'reader':expected,'ref_s':seconds,
        'ok':log['reason']=='done' and answer==expected})

def check_decimal(reader, client, profile):
 from decimal import Decimal, InvalidOperation
 from app.text2sql.fluent_display import _duration_values, _decimal_text
 for key, question in (
     ("ت-۱", "این ماه جمعاً چقدر روی پرونده‌ها کار شده؟"),
     ("ت-۲", "این ماه کی بیشترین ثبت زمان را داشته؟")):
  value, log = ask(client,profile,question)
  table=display_rows(value)
  if key=="ت-۱":
   sql="SELECT SUM(new_TimeMin) AS n FROM dbo.new_CaseTimers WHERE CreatedOn>=? AND CreatedOn<?"
  else:
   sql=("SELECT TOP (5) SUM(new_TimeMin) AS n FROM dbo.new_CaseTimers "
        "WHERE CreatedOn>=? AND CreatedOn<? GROUP BY new_RefToUserName ORDER BY n DESC,new_RefToUserName")
  expected,seconds=ref(reader,sql,bounds("this_month"))
  numbers=[]
  for row in table:
   for v in row.values():
    try:
     numbers.append(Decimal(str(v).replace(",","")))
    except InvalidOperation:
     pass
  expected=[Decimal(_decimal_text(Decimal(str(row["n"])))) for row in expected]
  detail=(value.get("meta") or {}).get("fluent_result")
  guard,guard_trace,durations=None,None,set()
  if detail:
   payload={**profile,"question":question,"session_id":value["session_id"],"fluent_result_id":detail["id"]}
   for attempt in range(3):
    response=client.post("/api/chat",json=payload)
    outcome=response.json()
    guard=(outcome.get("meta") or {}).get("status")
    guard_trace=response.headers.get("x-trace-id")
    if guard!="provider_temporary" and response.status_code not in (429,503):
     break
    save({"item":key,"group":"fluent_retry","trace":guard_trace,"guard":guard})
    if attempt<2:time.sleep(60)
   durations=_duration_values(outcome.get("answer",""))
  correct=(log["reason"]=="done" and bool(numbers) and bool(expected) and numbers==expected[:len(numbers)]
           and guard=="accepted" and divmod(expected[0],Decimal(60)) in durations)
  save({**log,"group":"decimal","item":key,"answer":numbers,"reader":expected,
        "ref_s":seconds,"guard":guard,"fluent_trace":guard_trace,
        "durations":sorted(durations),"ok":correct,
        "columns":list(table[0]) if table else [],"sql_shape": "sum" if "SUM(" in str((value.get("meta") or {}).get("executed_sql")).upper() else "other"})

def check_people(reader,client):
 doc=wait_cards(client)
 now=datetime.fromisoformat(doc["as_of"])
 active={card["title"]:card for card in doc["cards"]}
 configs={A:("CreatedByName"," AND ActivityTypeCode NOT IN (?,?)",(10119,10121)),
          T:("new_RefToUserName","",())}
 for title,(field,filter_sql,extra) in configs.items():
  card=active[title]
  detail=card.get("detail") or {}
  table,pk=SOURCES[title]
  start,end=bounds("today",now)
  if not card["today"]:
   latest,_=one(reader,f"SELECT MAX(CreatedOn) AS d FROM {table} WHERE CreatedOn<?{filter_sql}",(start,*extra))
   observed=calculate_temporal_bounds("today",now=datetime.fromisoformat(str(latest)))
   start,end=bounds("yesterday",observed.start_tehran+timedelta(days=1))
  values,seconds=ref(reader,
    f"SELECT TOP (10) [{field}] AS who, COUNT_BIG([{pk}]) AS n FROM {table} "
    f"WHERE CreatedOn>=? AND CreatedOn<? AND [{field}] IS NOT NULL{filter_sql} "
    f"GROUP BY [{field}] ORDER BY n DESC,[{field}]",(start,end,*extra),10)
  expected,elapsed=one(reader,f"SELECT COUNT_BIG(DISTINCT [{field}]) AS n FROM {table} "
    f"WHERE CreatedOn>=? AND CreatedOn<?{filter_sql}",(start,end,*extra))
  people=detail.get("people",[])
  equal_names=[v[0].removesuffix(" (کاربر سیستمی)") for v in people]==[v["who"] for v in values]
  compare_day=detail.get("day") is not None and datetime.fromisoformat(detail["day"]).astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="milliseconds")==start
  save({"group":"people","item":title,"trace":card["trace"],"reader":[v["n"] for v in values],
        "answer":[v[1] for v in people],"day":start,"previous":detail.get("previous"),
        "total":detail.get("people_total"),"ref_total":expected,"ref_s":seconds+elapsed,
        "system_tagged":any(v[0].endswith(" (کاربر سیستمی)") for v in people),
        "ok":equal_names and compare_day and detail.get("people_total")==expected
             and [v[1] for v in people]==[v["n"] for v in values]})

def check_recent(reader,client):
 doc=wait_cards(client)
 now=datetime.fromisoformat(doc["as_of"])
 cfg={
  A:("CreatedByName","ActivityTypeCode","Subject"),
  T:("new_RefToUserName",None,None),
 }
 categories={4202:"ایمیل",10011:"پیامک",4206:"حل پرونده",4212:"وظیفه",4201:"قرار ملاقات",4210:"تماس تلفنی",
             4208:"بستن فرصت",4251:"قرار تکرارشونده",10816:"پیام واتس‌اپ",4211:"بستن پیشنهاد قیمت",4209:"بستن سفارش"}
 for card in doc["cards"]:
  title=card["title"]
  table,key=SOURCES[title]
  recent=card.get("recent") or {}
  start,end=bounds("today",now)
  clause=" AND ActivityTypeCode NOT IN (?,?)" if title==A else ""
  extra=(10119,10121) if title==A else ()
  if not card["today"]:
   latest,_=one(reader,f"SELECT MAX(CreatedOn) AS d FROM {table} WHERE CreatedOn<?{clause}",(start,*extra))
   if latest is None:
    save({"group":"recent","item":title,"answer":len(recent.get("rows",[])),"reader":0,"trace":card["trace"],
          "ok":not recent.get("error") and recent.get("rows")==[] and recent.get("day") is None})
    continue
   past=calculate_temporal_bounds("today",now=datetime.fromisoformat(str(latest)))
   start,end=bounds("yesterday",past.start_tehran+timedelta(days=1))
  selectors=["CreatedOn"]
  if title in cfg:
   selectors += [entry for entry in cfg[title] if entry]
  projection=", ".join(f"[{column}]" for column in selectors)
  records,elapsed=ref(reader,f"SELECT TOP (10) {projection} FROM {table} WHERE CreatedOn>=? AND CreatedOn<?{clause}"
                      f" ORDER BY CreatedOn DESC,[{key}] DESC",(start,end,*extra),10)
  expected=[]
  for row in records:
   date=datetime.fromisoformat(str(row["CreatedOn"]))
   date=date if date.tzinfo else date.replace(tzinfo=timezone.utc)
   out=[date.astimezone(TZ).strftime("%H:%M")]
   if title in cfg:
    person,category,name=cfg[title]
    out.append(row[person])
    if category:out.append(categories.get(row[category],"نامشخص"))
    if name:out.append(row[name])
   expected.append(out)
  if title==A and all(row[2]=="نامشخص" for row in expected):
   expected=[row[:2]+row[3:] for row in expected]
  seen=recent.get("rows",[])
  observed=[]
  for row in seen:
   projected=row[:len(selectors)] if title in cfg else row[:1]
   projected=list(projected)
   if title in cfg and len(projected)>1 and isinstance(projected[1],str):
    projected[1]=projected[1].removesuffix(" (کاربر سیستمی)")
   observed.append(projected)
  same_date=recent.get("day") and datetime.fromisoformat(recent["day"]).astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="milliseconds")==start
  save({"group":"recent","item":title,"answer":len(observed),"reader":len(expected),"day":start,
        "trace":card["trace"],"ref_s":elapsed,
        "ok":bool(same_date and not recent.get("error") and observed==expected)})

def check_periods(reader,client):
 doc=wait_cards(client)
 now=datetime.fromisoformat(doc["as_of"])
 cards={c["title"]:c for c in doc["cards"]}
 details={A:("CreatedByName"," AND ActivityTypeCode NOT IN (?,?)",(10119,10121)),T:("new_RefToUserName","",())}
 for title,(field,clause,extra) in details.items():
  card=cards[title]
  table,key=SOURCES[title]
  for window,period in (("today","today"),("month","this_month")):
   start,end=bounds(period,now)
   detail=card.get("period_people",{}).get(window,{})
   sql=f"SELECT TOP (10) [{field}] AS name,COUNT_BIG([{key}]) AS n FROM {table} WHERE CreatedOn>=? AND CreatedOn<? AND [{field}] IS NOT NULL{clause} GROUP BY [{field}] ORDER BY n DESC,[{field}]"
   records,seconds=ref(reader,sql,(start,end,*extra),10)
   expected_total,elapsed=one(reader,f"SELECT COUNT_BIG(DISTINCT [{field}]) AS n FROM {table} WHERE CreatedOn>=? AND CreatedOn<?{clause}",(start,end,*extra))
   points=detail.get("people",[])
   expected=[row["n"] for row in records]
   actual=[pair[1] for pair in points]
   same_names=[pair[0].removesuffix(" (کاربر سیستمی)") for pair in points]==[row["name"] for row in records]
   save({"group":"clicked_window","item":title,"window":window,"trace":card["trace"],
         "answer":actual,"reader":expected,"total":detail.get("people_total"),"reader_total":expected_total,
         "ref_s":round(seconds+elapsed,2),"ok":actual==expected and same_names and detail.get("people_total")==expected_total})

def check_chips(reader,client,profile,offset=0,repeat=3):
 questions=("این ماه در داینامیکس چه خبر بوده؟",)
 for title in (A,T,"تیکت‌ها"):
  for index in range(offset+1,offset+repeat+1):
   for attempt in range(3):
    value,general=ask(client,profile,questions[0],attempt_limit=1)
    meta=value.get("meta") or {}
    choices=meta.get("candidate_options") or []
    options=[choice.get("label") for choice in choices]
    chosen=next((choice for choice in choices if choice.get("label")==title),None)
    if chosen and meta.get("choice_kind")=="report_source" and "همه" not in options:
     answer,clicked=ask(client,profile,title,value["session_id"],chosen["id"],attempt_limit=1)
    else:
     answer,clicked={},general
    transient=clicked["reason"]=="provider_temporary" or clicked["http"] in (429,503)
    if not transient or attempt==2:break
    time.sleep(60)
   expected,seconds=run_count(reader,title,"this_month")
   received=first_value(display_rows(answer))
   save({"group":"chips","item":title,"case":index,"answer":received,"reader":expected,"ref_s":seconds,
         "trace":clicked["trace"],"question_trace":general["trace"],"options":options,"reason":clicked["reason"],
         "ok":bool(chosen and clicked["reason"]=="done" and received==expected and "همه" not in options)})
 value,log=ask(client,profile,"تیکت‌های باز چندتاست؟")
 expected,seconds=one(reader,"SELECT COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE StateCode=0",())
 received=first_value(display_rows(value))
 choices=(value.get("meta") or {}).get("candidate_options",[])
 save({**log,"group":"chips","item":"R01","answer":received,"reader":expected,"ref_s":seconds,
       "ok":log["reason"]=="done" and received==expected and not choices})

def regression_extra(reader,client,profile):
 for label,question in (
     ("R04","پنج مشتری برتر از نظر تیکت"),
     ("R05","فرصت‌های باز چندتاست؟"),
     ("سرنخ ماه","این ماه چند سرنخ ثبت شده؟")):
  value,log=ask(client,profile,question)
  table=display_rows(value)
  if label=="R04":
   rows,seconds=ref(reader,"SELECT TOP (5) COUNT_BIG(IncidentId) AS n FROM dbo.Incident "
        "WHERE CustomerId IS NOT NULL GROUP BY CustomerId,CustomerIdType ORDER BY n DESC,CustomerId,CustomerIdType",(),5)
   expected=[row["n"] for row in rows]
   answer=[v for row in table for v in row.values() if type(v) is int]
  elif label=="R05":
   expected,seconds=one(reader,"SELECT COUNT_BIG(OpportunityId) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (?,?)",(1,2))
   answer=first_value(table)
  else:
   expected,seconds=run_count(reader,"سرنخ‌ها","this_month")
   answer=first_value(table)
  save({**log,"group":"chat","item":label,"answer":answer,"reader":expected,"ref_s":seconds,
        "ok":log["reason"]=="done" and answer==expected})

def invalid_key_isolated():
 import socket, threading, uvicorn
 from app.sql_agent.owner_diagnostics import TraceSink
 from app.text2sql.live import OwnerModel
 from app.providers.gemini import GeminiProvider
 listener=socket.socket()
 with closing(listener):
  listener.bind(("127.0.0.1",18006))
 os.environ.update(DASHBOARD_TAB="true",DASHBOARD_DETAIL="true",RESULT_CHART="true",DEFAULT_TIME_CREATEDON="true",
                   GEMINI_API_KEY="isolated-dashboard-test-invalid")
 get_settings.cache_clear()
 with TemporaryDirectory(prefix="delivery-invalid-key-") as directory:
  original=TraceSink.__init__
  def isolated_trace(self,_folder,*args,**kwargs):
   original(self,Path(directory)/"trace",*args,**kwargs)
  with patch.object(TraceSink,"__init__",isolated_trace), patch.object(
          OwnerModel,"select",side_effect=AssertionError("unexpected model selection")) as selected, patch.object(
          GeminiProvider,"generate",side_effect=AssertionError("unexpected provider dispatch")) as sent:
   app=runtime.build_runtime(18004)
   server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=18006,log_config=None,access_log=False))
   worker=threading.Thread(target=server.run,daemon=True)
   worker.start()
   try:
    for _ in range(80):
     if server.started:break
     if not worker.is_alive():raise RuntimeError("isolated_listener")
     time.sleep(.25)
    with httpx.Client(base_url="http://127.0.0.1:18006",headers={"Origin":URL,"Host":"127.0.0.1:18004"},
                      timeout=30,trust_env=False) as client:
     qp(client,app.state.owner_sessions.issue_bootstrap())
     doc=wait_cards(client)
    cards=doc["cards"]
    ok=bool(doc.get("updated_at") and doc["version"]==20 and set(SOURCES)=={c["title"] for c in cards}
            and not any(c.get("error") or c.get("recent",{}).get("error") for c in cards)
            and selected.call_count==sent.call_count==0)
    save({"group":"invalid-key","port":18006,"pid":os.getpid(),"active":doc["version"],
          "cards":len(cards),"failed_cards":sum(bool(c.get("error") or c.get("recent",{}).get("error")) for c in cards),
          "model_selections":selected.call_count,"provider_calls":sent.call_count,"ok":ok,
          "traces":[c["trace"] for c in cards]})
   finally:
    server.should_exit=True
    worker.join(timeout=18)
    save({"group":"isolated-shutdown","closed":not worker.is_alive()})

def resume_activity(reader,client,profile):
 question="این ماه چه کسی بیشترین فعالیت را داشته؟"
 value,log=ask(client,profile,question)
 rows,seconds=ref(reader,"SELECT TOP (5) COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer "
    "WHERE CreatedOn>=? AND CreatedOn<? AND ActivityTypeCode NOT IN (?,?) AND CreatedByName IS NOT NULL "
    "GROUP BY CreatedByName ORDER BY n DESC,CreatedByName",bounds("this_month")+(10119,10121),5)
 expected=[row["n"] for row in rows]
 received=[v for row in display_rows(value) for v in row.values() if type(v) is int]
 save({**log,"group":"chat","item":"رتبهٔ ماه، صورت دوم","answer":received,"reader":expected,"ref_s":seconds,
       "system_tagged":sum(isinstance(v,str) and "(کاربر سیستمی)" in v for row in display_rows(value) for v in row.values()),
       "ok":log["reason"]=="done" and received==expected})

def main():
 if MODE=="no-key":
  return invalid_key_isolated()
 with closing(settings_ref()) as reader, httpx.Client(base_url=URL,headers={'Origin':URL},timeout=110,trust_env=False) as client:
  status=runtime_control()
  profile=qp(client,runtime_control('bootstrap')['bootstrap'])
  probe=client.get('/api/schema/versions')
  doc=probe.json()
  assert doc['active']==20
  save({'group':'status','active':doc['active'],'pid':status['pid'],'build':status['build_id'],
        'trace':probe.headers.get('x-trace-id'),'flags':{key:doc['flags'].get(key) for key in (
          'DASHBOARD_TAB','RESULT_CHART','DASHBOARD_DETAIL','SOURCE_CHIPS')},
        'sql_total':status.get('sql_total'),'native_sql_attempts':status.get('native_sql_attempts')})
  if MODE.startswith('zero'):
   dashboard(reader,client)
   check_zero(reader,client,profile)
  elif MODE.startswith('dec'):
   check_decimal(reader,client,profile)
  elif MODE.startswith('people'):
   check_people(reader,client)
  elif MODE.startswith('recent'):
   check_recent(reader,client)
  elif MODE.startswith('period'):
   check_periods(reader,client)
  elif MODE.startswith('chips'):
   check_chips(reader,client,profile,repeat=1 if MODE=='chips-smoke' else 3)
  elif MODE.startswith('resume'):
   dashboard(reader,client)
   check_zero(reader,client,profile)
   regression_extra(reader,client,profile)
   check_decimal(reader,client,profile)
   resume_activity(reader,client,profile)
  elif MODE=='regression-final':
   dashboard(reader,client)
   check_zero(reader,client,profile)
   regression_extra(reader,client,profile)
  elif MODE=='health':
   result=client.get('/api/dashboard/owner').json()
   save({'group':'health','version':result.get('version'),'cards':len(result.get('cards',[])),
         'healthy_cards':sum(not card.get('error') for card in result.get('cards',[]))})
try:
 main()
except Exception as error:
 import traceback
 save({'exception':type(error).__name__,'category':getattr(error,'error_category',None),
       'frames':[(Path(p).name,n,f) for p,n,f,_ in traceback.extract_tb(error.__traceback__)][-9:]})
 sys.exit(1)
