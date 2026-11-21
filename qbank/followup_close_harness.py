
import sys,os
from pathlib import Path
from unittest.mock import patch

ROOT=Path.cwd()
QBANK=ROOT.parent.parent/'dynamics-text2sql-20261110/qbank'
LAUNCHER=ROOT.parent.parent/'dynamics-sales-b-20261104/launch_b.py'

def configured_child(mode):
    from scripts.run_owner_acceptance_harness import run_harness

    os.environ.update(GEMINI_KEY_FROM_ENV='true', UNIFIED_CHAT_ENABLED='true',
                      TEXT2SQL_ENABLED='true', OFFLINE_RULES_ENABLED='false',
                      SCHEMA_BUILDER_ENABLED='true', FLUENT_ANSWER_ENABLED='true',
                      PENDING_SOURCE_FOLLOWUP='true', OVERVIEW_SUMMARY='true')
    run_harness(LAUNCHER,Path(__file__).resolve(),'child',mode)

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
FILE=QBANK/f'FOLLOWUP-CLOSE-{MODE.upper()}.json'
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
def ask(client,profile,question,session=None):
    payload={**profile,'question':question}
    if session:
        payload['session_id']=session
    max_attempts=2 if MODE.startswith('regression-extra-') else 3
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

def memory_app():
    from app.text2sql.schema_manager import SchemaManager
    original=SchemaManager.installation_for
    names={'activitypointer','incident','new_casetimers'} if MODE.startswith('overlay') else set()
    def projected(self,installation,rid):
        current=original(self,installation,rid)
        return replace(current,sources={key:{**spec,'overview_include':spec['table'].casefold() in names}
                                       for key,spec in current.sources.items()})
    return projected

def with_loopback_peer(app):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 51000)}
        await app(scope, receive, send)
    return wrapped

def overlay_cases(client, profile, reader):
    tests=[('امروز داینامیکس چه خبره؟','day',False),
           ('این ماه چیا شده؟','month',False),('این هفته وضع چطور بوده؟','week',False),
           ('امروز در تیکت‌ها چه خبره؟','day',True)]
    for question,which,tickets_only in tests:
        value,log=ask(client,profile,question)
        save({**log, 'summary_attempt': True})
        bounds=period(which)
        definitions={
            'فعالیت‌های کاربران': ('dbo.ActivityPointer','ActivityId','ActivityTypeCode NOT IN (?,?)',(10119,10121)),
            'تیکت‌ها': ('dbo.Incident','IncidentId','',()),
        }
        sources=client.get('/api/schema/versions').json()['sources']
        if any('casetimers' in k.casefold() for k in sources):
            definitions['زمان‌سنج پرونده‌ها']=('dbo.new_CaseTimers','new_CaseTimersId','',())
        expected,delay={},0
        for title,(obj,key,extra,params) in definitions.items():
            if tickets_only and title!='تیکت‌ها':
                continue
            conjunction=(' AND '+extra) if extra else ''
            rows,seconds=ref(reader,f'SELECT COUNT_BIG([{key}]) AS n FROM {obj} WHERE CreatedOn >= ? AND CreatedOn < ?'+conjunction,bounds+params,1)
            expected[title]=first_value(rows)
            delay+=seconds
        tables=value.get('meta',{}).get('related_tables',[])
        totals={table['title']:next(iter(row.values())) if not row else row.get('تعداد',list(row.values())[-1])
                for table in tables for row in table.get('rows',[])[:1]}
        executed=value.get('meta',{}).get('executed_sql',[])
        joins=any(' JOIN ' in s.upper() for s in executed)
        log.update(answers=totals,reader=expected,no_join=not joins,read_s=round(delay,2),
                   matched=totals==expected and log['path']=='overview' and not joins,
                   summary_rows={table['title']:len(table.get('rows',[])) for table in tables})
        save(log)

def pending_cases(client,profile,reader):
    tests=[('فعالیت های کاربران','day','dbo.ActivityPointer','ActivityId', (10119,10121)),
           ('تیکت‌ها','day','dbo.Incident','IncidentId',()),
           ('سرنخ‌ها','month','dbo.LeadBase','LeadId',())]
    for index,(name,which,obj,key,codes) in enumerate(tests):
        question='امروز داینامیکس چه خبره؟' if which=='day' else 'این ماه چه خبر بوده؟'
        initial,opening=ask(client,profile,question)
        assert initial.get("session_id"), opening
        if index==0:
            refused,again=ask(client,profile,'همه',initial['session_id'])
            msg=refused.get('answer','')
            again.update(label='pending-all',matched='یکی از منابع فعال' in msg and not refused.get('meta',{}).get('query_executed'))
            save(again)
        value,log=ask(client,profile,name,initial['session_id'])
        sql=f'SELECT COUNT_BIG([{key}]) AS n FROM {obj} WHERE CreatedOn >= ? AND CreatedOn < ?'
        if codes:
            sql+=' AND ActivityTypeCode NOT IN (?,?)'
        rows,delay=ref(reader,sql,period(which)+codes,1)
        shown=(value.get('table') or {}).get('rows',[])
        value_cell=first_value(shown)
        actual=value_cell if type(value_cell) is int else len(shown) if shown else None
        expected=first_value(rows)
        save({**log,'label':'pending-title','opening':opening['trace'],'number':actual,'reader':expected,
              'reader_seconds':delay,'matched':expected is not None and actual==expected})
    initial,opening=ask(client,profile,'امروز داینامیکس چه خبره؟')
    value,log=ask(client,profile,'فرصت‌های باز چندتاست؟',initial['session_id'])
    rows,delay=ref(reader,'SELECT COUNT_BIG(OpportunityId) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)',(),1)
    actual=first_value((value.get('table') or {}).get('rows',[]))
    save({**log,'label':'pending-unrelated','number':actual,'reader':first_value(rows),'matched':actual==first_value(rows)})

def main():
    reader=settings_ref()
    try:
        if MODE.startswith('pending') or MODE.startswith('regression'):
            with httpx.Client(base_url=URL,headers={'Origin':URL},timeout=110,trust_env=False) as client:
                profile=qp(client,control(18004,'bootstrap')['bootstrap'])
                probe=client.get('/api/schema/versions').json()
                save({'active':probe['active'],'flags':probe['flags'],'run':MODE,'served':True})
                (pending_cases if MODE.startswith('pending') else regression_cases)(client,profile,reader)
        else:
            from fastapi.testclient import TestClient
            from app.text2sql.schema_manager import SchemaManager
            assert Path(ui_info.__file__).resolve().is_relative_to(ROOT/'backend')
            from app.sql_agent.owner_diagnostics import TraceSink
            from app.text2sql.service import Service
            original_trace, original_service=TraceSink.__init__,Service.__init__
            with TemporaryDirectory(prefix='lunatech-overview-') as tmp, ExitStack() as stack:
                def trace_init(self,_folder,*args,**kwargs):
                    original_trace(self,Path(tmp)/'traces',*args,**kwargs)
                def service_init(self,installation,model,reader,ledger,_audit,**kwargs):
                    original_service(self,installation,model,reader,ledger,Path(tmp)/'audit.jsonl',**kwargs)
                stack.enter_context(patch.object(SchemaManager,'installation_for',memory_app()))
                stack.enter_context(patch.object(TraceSink,'__init__',trace_init))
                stack.enter_context(patch.object(Service,'__init__',service_init))
                app=runtime.build_runtime(18004)
                client=stack.enter_context(TestClient(with_loopback_peer(app),base_url=URL,headers={'Origin':URL}))
                profile=qp(client,app.state.owner_sessions.issue_bootstrap())
                probe=client.get('/api/schema/versions').json()
                assert probe['active']==19 and probe['flags']['OVERVIEW_SUMMARY']
                save({'active':probe['active'],'flags':probe['flags'],'run':MODE,'served':False,
                      'ui_info':str(Path(ui_info.__file__).resolve())})
                overlay_cases(client,profile,reader)
                rows=[json.loads(line) for line in (Path(tmp)/'audit.jsonl').read_text(encoding='utf-8').splitlines()]
                save({'metrics':[{k:r.get(k) for k in ('request_id','overview_sources','code','model_calls','elapsed_ms')}
                                 | {'sql_stages':[x.get('stage') for x in r.get('sql_attempts',[])]} for r in rows]})
    finally:
        reader.close()

if MODE.startswith('regression'):
    exec((QBANK/'followup_close_regression.py').read_text(encoding='utf-8'))
try:
    main()
except Exception as error:
    import traceback
    save({'exception':type(error).__name__,'error_category':getattr(error,'error_category',None),'frames':[(Path(p).name,n,fn) for p,n,fn,_ in traceback.extract_tb(error.__traceback__)][-9:]})
    sys.exit(1)
