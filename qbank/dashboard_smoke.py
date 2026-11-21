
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


def run():
    from contextlib import closing
    with closing(settings_ref()) as reader, httpx.Client(base_url=URL,headers={'Origin':URL},timeout=110,trust_env=False) as client:
        info=control(18004); assert info and info['ready']
        profile=qp(client,control(18004,'bootstrap')['bootstrap'])
        save({k:info[k] for k in ('pid','build_id','provider','model')} | {'active':client.get('/api/schema/versions').json()['active']})
        tests=[
            ('A1','امروز چه فعالیت‌هایی ثبت شده؟',
             'SELECT COUNT_BIG(ActivityId) AS n FROM dbo.ActivityPointer WHERE CreatedOn>=? AND CreatedOn<? AND ActivityTypeCode NOT IN (?,?)',
             lambda:period('day')+(10119,10121)),
            ('R05','فرصت‌های باز چندتاست؟','SELECT COUNT_BIG(OpportunityId) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)',lambda:()),
            ('Lead','این ماه چند سرنخ ثبت شده؟','SELECT COUNT_BIG(LeadId) AS n FROM dbo.LeadBase WHERE CreatedOn>=? AND CreatedOn<?',lambda:period('month')),
        ]
        if MODE.startswith('final'):
            tests.append(('R14','لیست فرصت‌های باز','SELECT COUNT_BIG(OpportunityId) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)',lambda:()))
        for label, question, sql, args in tests:
            value, log=ask(client,profile,question)
            result,elapsed=ref(reader,sql,args(),1)
            rows=(value.get('table') or {}).get('rows',[])
            seen=len(rows) if label in ('A1','R14') else first_value(rows)
            ok=log['reason']=='done'
            save({**log,'label':label,'answer':seen if ok else None,'reader':first_value(result),
                  'reader_seconds':elapsed,'equal':ok and seen==first_value(result)})
try:
    run()
except Exception as error:
    import traceback
    save(dict(exception=type(error).__name__,category=getattr(error,'error_category',None),
              frames=[(Path(p).name,n,f) for p,n,f,_ in traceback.extract_tb(error.__traceback__)][-8:]))
    sys.exit(1)
