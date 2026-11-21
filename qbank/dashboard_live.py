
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
FILE=QBANK/f'DASHBOARD-{MODE.upper()}.json'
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

def metrics(reader,client):
    doc=wait_cards(client)
    save({'label':'dashboard-status','version':doc['version'],'cached':bool(doc.get('updated_at')),
          'cards':len(doc['cards']),'as_of':doc.get('as_of'),
          'errors':[{'title':c['title'],'trace':c['trace'],'query_ms':c['query_ms']} for c in doc['cards'] if c.get('error')]})
    if not doc.get('updated_at'):
        return
    from app.sql_agent.temporal_contract import calculate_temporal_bounds
    now=datetime.fromisoformat(doc['as_of'])
    cards={c['title']:c for c in doc['cards']}
    topics=[
        ('فعالیت‌های کاربران','dbo.ActivityPointer','ActivityId',(10119,10121),('today','month')),
        ('سرنخ‌ها','dbo.LeadBase','LeadId',(),('month',)),
        ('تیکت‌ها','dbo.Incident','IncidentId',(),('today','month')),
    ]
    for title,table,key,codes,windows in topics:
        c=cards.get(title,{})
        sql=f'SELECT COUNT_BIG([{key}]) AS n FROM {table} WHERE CreatedOn>=? AND CreatedOn<?'
        if codes:
            sql+=' AND ActivityTypeCode NOT IN (?,?)'
        for window in windows:
            bounds=calculate_temporal_bounds('today' if window=='today' else 'this_month',now=now)
            expected,t=one(reader,sql,tuple(item.isoformat(timespec='milliseconds') for item in bounds)+codes)
            actual=c.get(window)
            save({'label':title+' '+window,'answer':actual,'reader':expected,'equal':actual==expected,
                  'trace':c.get('trace'),'ms':c.get('query_ms',{}).get('totals'),'reader_seconds':t})
    bounds=calculate_temporal_bounds('this_month',now=now)
    params=tuple(item.isoformat(timespec='milliseconds') for item in bounds)+(10119,10121)
    expected,t=ref(reader,'SELECT TOP (5) CreatedByName, COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer WHERE CreatedOn>=? AND CreatedOn<? AND ActivityTypeCode NOT IN (?,?) AND CreatedByName IS NOT NULL GROUP BY CreatedByName ORDER BY n DESC,CreatedByName',params,5)
    card=cards.get('فعالیت‌های کاربران',{})
    actual=card.get('people')
    save({'label':'A2 داشبورد','answer':[x[1] for x in actual] if actual is not None else None,
          'reader':[x['n'] for x in expected],'equal': actual is not None and
              [(name.removesuffix(' (کاربر سیستمی)'),n) for name,n in actual]==[(x['CreatedByName'],x['n']) for x in expected],
          'trace':card.get('trace'),'ms':card.get('query_ms',{}).get('people'),'reader_seconds':t,
          'system_labels':sum('کاربر سیستمی' in x[0] for x in (actual or []))})

def alternate(reader):
    import uvicorn, threading
    from tempfile import TemporaryDirectory
    from app.sql_agent.owner_diagnostics import TraceSink
    from app.text2sql.live import OwnerModel
    from app.providers.gemini import GeminiProvider
    os.environ.update(DASHBOARD_TAB='true',GEMINI_API_KEY='dashboard-test-invalid')
    get_settings.cache_clear()
    with TemporaryDirectory(prefix='dashboard-test-') as directory:
        original=TraceSink.__init__
        def separated(self,_folder,*a,**kw):
            original(self,Path(directory)/'trace',*a,**kw)
        with patch.object(TraceSink,'__init__',separated), patch.object(
                OwnerModel,'select',side_effect=AssertionError('dashboard attempted model')) as selected, patch.object(
                GeminiProvider,'generate',side_effect=AssertionError('dashboard dispatched provider')) as sent:
            app=runtime.build_runtime(18004)
            server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=18006,log_config=None,access_log=False))
            worker=threading.Thread(target=server.run,daemon=True)
            worker.start()
            try:
                for _ in range(80):
                    if server.started:
                        break
                    if not worker.is_alive():
                        raise RuntimeError('separate_listener')
                    time.sleep(0.25)
                with httpx.Client(base_url='http://127.0.0.1:18006',headers={'Origin':URL,'Host':'127.0.0.1:18004'},
                                   timeout=30,trust_env=False) as client:
                    token=app.state.owner_sessions.issue_bootstrap()
                    qp(client,token)
                    metrics(reader,client)
                save({'label':'negative-key','port':18006,'model_select_calls':selected.call_count,
                      'provider_calls':sent.call_count,'invalid_key':True})
            finally:
                server.should_exit=True
                worker.join(timeout=18)
                save({'label':'alternate-shutdown','closed':not worker.is_alive()})

def charts(reader,client,profile):
    cases=[('A2','این ماه چه کسی بیشترین فعالیت را داشته؟'),('R04','پنج مشتری برتر از نظر تیکت')]
    for label, question in cases:
        value,log=ask(client,profile,question)
        table=value.get('table') or {}
        rows=table.get('rows',[])
        actual=[item for row in rows for item in row.values() if type(item) is int]
        if label=='A2':
            sql=('SELECT TOP (5) COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer WHERE CreatedOn>=? AND CreatedOn<? '
                 'AND ActivityTypeCode NOT IN (?,?) GROUP BY CreatedByName ORDER BY n DESC')
            params=period('month')+(10119,10121)
        else:
            sql=('SELECT TOP (5) COUNT_BIG(IncidentId) AS n FROM dbo.Incident WHERE CustomerId IS NOT NULL '
                 'AND CustomerIdType IN (1,2) GROUP BY CustomerId,CustomerIdType ORDER BY n DESC')
            params=()
        ref_rows,seconds=ref(reader,sql,params,5)
        expected=[row['n'] for row in ref_rows]
        plot=None
        if table.get('chart_candidate'):
            program="import { resultChart } from './frontend/src/utils/resultChart.js'; import { readFileSync } from 'node:fs'; const c=resultChart(JSON.parse(readFileSync(0, 'utf8'))); console.log(JSON.stringify(c && c.points.map(p=>p[1])));"
            tested=subprocess.run(['node','--input-type=module','--eval',program],input=json.dumps(table,ensure_ascii=False).encode('utf-8'),
                                  cwd=ROOT,capture_output=True)
            if tested.returncode==0:
                plot=json.loads(tested.stdout)
        save({**log,'label':label,'answer':actual,'reader':expected,'reader_seconds':seconds,
              'equal':log['reason']=='done' and actual==expected,'columns':len(table.get('columns',[])),
              'candidate':table.get('chart_candidate'),'plot':plot,'chart_equal':plot is not None and plot==actual==expected})

def runtime_control(action=None):
    for _ in range(12):
        result=control(18004,action)
        if result:
            return result
        time.sleep(0.5)
    raise RuntimeError('owner_control_unavailable')

def run():
    from contextlib import closing
    with closing(settings_ref()) as reader:
        if MODE=='no-key':
            alternate(reader)
        else:
            with httpx.Client(base_url=URL,headers={'Origin':URL},timeout=110,trust_env=False) as client:
                info=runtime_control()
                profile=qp(client,runtime_control('bootstrap')['bootstrap'])
                save({k:info[k] for k in ('pid','build_id','provider','model')} |
                     {'flags':client.get('/api/schema/versions').json()['flags']})
                if MODE.startswith('charts'):
                    charts(reader,client,profile)
                else:
                    metrics(reader,client)
try:
    run()
except Exception as error:
    import traceback
    save(dict(exception=type(error).__name__,category=getattr(error,'error_category',None),
              frames=[(Path(p).name,n,f) for p,n,f,_ in traceback.extract_tb(error.__traceback__)][-8:]))
    sys.exit(1)
