"""Read-only comparison through the authenticated owner SSE API."""
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
import httpx

sys.stdout.reconfigure(encoding='utf-8')
out=Path(__file__).resolve().parent
manifest=Path(sys.argv[1])
meta=json.loads(manifest.read_text(encoding='utf-8-sig'))
port=int(meta['port'])
if port not in (18004,18005):
    raise SystemExit('Unexpected port')
os.environ['LUNATECH_OWNER_STATE_DIR']=meta['path']
sys.path.insert(0,str(Path.cwd()/'backend'))
from app.sql_agent.owner_local_control import control
origin=f'http://127.0.0.1:{port}'
expected_build=sys.argv[2]
commit=sys.argv[3]
deadline=datetime.fromisoformat('2026-11-09T15:57:18+00:00')
destination=out/(commit+'.json')
results=[]
cases=[
 ('warm','سلام'),('a','قدیمی‌ترین تیکت باز کدام است؟'),('b','نیرو فراب چند تیکت زده؟'),
 ('c','تیکت‌های باز مائده خراسانی'),('d','چند فرصت باز داریم؟'),
 ('e','بزرگ‌ترین فرصت باز کدام است؟'),('f','بیشترین مبلغ فاکتور نگین سنگ کریمی'),
]
assert all('CAS-03935' not in q for _,q in cases)
digits=str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789')
ticket_re=re.compile(r'\bCAS-\d+(?:-[A-Z0-9]+)?\b',re.I)
blocked=re.compile(r'\bCAS[-\s]*0*3935\b',re.I)
fields_allowed=re.compile(r'count|amount|price|statuscode|statecode|owneridname|ticketnumber|estimatedvalue|actualvalue|row_count',re.I)

def persist(row):
    results.append(row)
    tmp=destination.with_suffix('.tmp')
    tmp.write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    tmp.replace(destination)
    print(json.dumps({k:row.get(k) for k in ('case','status','reason','request_id','trace_id','duration_ms','rows','line','fields','tickets','error')},ensure_ascii=False),flush=True)

def ps_names():
    with httpx.Client(trust_env=False,timeout=5) as local:
        return [m['name'] for m in local.get('http://127.0.0.1:11434/api/ps').json()['models']]

def ask(http,key,q,prior=None):
    if datetime.now(timezone.utc)>=deadline:
        return None
    request_id=str(uuid.uuid4())
    payload=dict(question=q,provider_mode='local',model='qwen2.5:14B',request_id=request_id,date_filter='all')
    if prior:
        payload['session_id']=prior['session']
        if prior['result_id']:payload['visible_result_id']=prior['result_id']
    started=time.perf_counter()
    text=[]
    tables=None
    result={}
    response_model=None
    session=None
    trace=None
    terminal=False
    transport=None
    failure=None
    before=ps_names()
    try:
        with http.stream('POST','/api/chat/stream',json=payload,headers={'Accept':'text/event-stream'}) as response:
            trace=response.headers.get('x-trace-id')
            transport=response.status_code
            if response.headers.get('x-lunatech-build')!=expected_build:
                failure='unexpected_build'
            elif transport!=200:
                failure=f'HTTP_{transport}'
            else:
                for line in response.iter_lines():
                    if not line.startswith('data: '):continue
                    event=json.loads(line[6:])
                    session=event.get('session_id') or session
                    request_id=event.get('request_id') or request_id
                    if event.get('model'):response_model=event['model']
                    kind=event.get('type')
                    if kind=='meta':
                        result=event.get('meta') or {}
                        tables=event.get('table')
                        trace=result.get('trace_id') or trace
                    elif kind=='token':
                        text.append(event.get('content') or '')
                    elif kind=='done':
                        terminal=True
                    elif kind=='error':
                        failure='sse_error'
    except (ValueError,httpx.HTTPError) as exc:
        failure=type(exc).__name__
    ms=round(1000*(time.perf_counter()-started))
    answer=''.join(text).strip()
    rows=(tables or {}).get('rows') or []
    cols=(tables or {}).get('columns') or []
    row_tickets=[[t.upper() for t in ticket_re.findall(' '.join(str(row.get(c) or '') for c in cols if re.search(r'ticket|number|شماره',c,re.I)).translate(digits))]
                 for row in rows if isinstance(row,dict)]
    protected=bool(blocked.search(answer.translate(digits)) or any(blocked.search(x) for group in row_tickets for x in group))
    line=answer.split('\n',1)[0] if answer else ''
    if protected or 'یادداشت' in line:
        line='[متن به‌علت محدودیت مأموریت ثبت نشد]'
    projected=[{c:row.get(c) for c in cols if fields_allowed.search(c)} for row in rows[:3] if isinstance(row,dict)]
    status=result.get('status')
    if protected:failure='protected_reference'
    error=bool(failure or not terminal or status in {'generation_failed','execution_failed','cancelled','timeout','failed'})
    output=dict(case=key,question=q,request_id=request_id,trace_id=trace,duration_ms=ms,status=status,
                reason=failure or result.get('reason'),code=result.get('code'),response_model=response_model,requested='local:qwen2.5:14B',
                rows=len(rows),tickets=[] if protected else list(dict.fromkeys(ticket_re.findall(answer.translate(digits)))),
                row_tickets=[] if protected else row_tickets,fields=[] if protected else projected,line=line,
                http=transport,query_executed=result.get('query_executed'),error=error,ollama_before=before,ollama_after=ps_names())
    persist(output)
    return dict(output=output,session=session,result_id=(tables or {}).get('result_id'))

with httpx.Client(base_url=origin,trust_env=False,timeout=None,headers={'Origin':origin}) as client:
    auth=control(port,'bootstrap')
    if not auth or client.post('/api/local-owner/bootstrap',json=auth).status_code!=200:
        raise SystemExit('Owner session unavailable')
    auth.clear()
    models=client.get('/api/chat/models').json().get('models',[])
    if not any(m.get('provider')=='local' and m.get('id')=='qwen2.5:14B' and m.get('available') for m in models):
        raise SystemExit('Approved model unavailable')
    if ps_names()!=['qwen2.5:14B']:
        raise SystemExit('Precondition failed: resident models differ')
    for key,q in cases:
        res=ask(client,key,q)
        if res is None:break
        if key=='warm' and ps_names()!=['qwen2.5:14B']:
            raise SystemExit('Warm-up changed resident models; controlled comparison paused')
        if key=='c':
            got=res['output']
            groups=got['row_tickets']
            safe=(not got['error'] and got['rows']==2 and len(groups)==2
                  and all(len(g)==1 and not blocked.search(g[0]) for g in groups)
                  and len({g[0] for g in groups})==2 and res['session'] and res['result_id'])
            if safe:
                ask(client,'c2','اولیش چی بوده',res)
            else:
                persist(dict(case='c2',question='اولیش چی بوده',error=True,reason='safe_two_row_reference_not_verified',line='ارجاع امن به ردیف اول احراز نشد'))
