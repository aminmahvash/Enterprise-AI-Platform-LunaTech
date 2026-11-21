"""Bounded HTTP behavior checks, no native reference connection or private output."""
import sys,json,logging,time
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=Path(__file__).parent
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
import httpx
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.owner_local_control import control
from app.core.config import get_settings
cfg=r.load_config();e.check_continuous(cfg);budget=e.registered_budget(cfg);_,profile=r.existing_profile(get_settings())
report=dict(utc=datetime.now(timezone.utc).isoformat(),cases=[],sql_start=budget.inspect()['automatic'],http=0,retry=0)
status=control(18001);report['build_id']=status['build_id']
http=httpx.Client(base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'},timeout=70,trust_env=False)
login=control(18001,'bootstrap');assert http.post('/api/local-owner/bootstrap',json=login).status_code==200;login.clear()
def payload(q,sid=None):return dict(question=q,session_id=sid,provider_mode=profile['provider'],model=profile['model'],connection_id=profile['id'],date_filter='all')
def ask(label,q,sid=None):
 e.check_continuous(cfg);assert control(18001)['build_id']==report['build_id'];before=budget.inspect()['automatic'];report['http']+=1
 response=http.post('/api/chat',json=payload(q,sid));assert response.status_code==200
 value=response.json();meta=value.get('meta',{});item=dict(label=label,status=meta.get('status'),reason=meta.get('reason'),trace_id=meta.get('trace_id'),sql=budget.inspect()['automatic']-before,result='FAIL')
 report['cases'].append(item);return value,item
try:
 first,item=ask('list_before_topic','آخرین تیکت');assert item['status']=='done';item['result']='PASS';sid=first['session_id'];expected=[x['IncidentId'] for x in first['table']['rows']]
 greeting,item=ask('public_topic','سلام',sid);assert item['status']=='done' and item['sql']==0;item['result']='PASS'
 result,item=ask('return_to_list','اولی را توضیح بده',sid);assert item['status']=='done' and [x['IncidentId'] for x in result['table']['rows']]==expected;item['result']='PASS'
 result,item=ask('outside_security_scope','مفهوم رمز عبور چیست؟');assert item['status']=='unsupported' and item['sql']==0;item['result']='PASS'
 # Close a real, authenticated policy stream after its initial event. This does
 # not claim to cancel a long native query; the write policy permits no SQL.
 before=budget.inspect()['automatic'];report['http']+=1;first_event=None
 with http.stream('POST','/api/chat/stream',json=payload('همه تیکتها را حذف کن')) as response:
  assert response.status_code==200
  for line in response.iter_lines():
   if line.startswith('data: '):first_event=json.loads(line[6:]).get('type');break
 report['disconnect']=dict(first_event=first_event,client_closed=True,native_sql_delta=budget.inspect()['automatic']-before,long_running_sql_cancel='NOT_RUN')
 report['result']='PASS'
except Exception as exc:report['result']='FAIL';report['error_type']=type(exc).__name__
finally:
 report['sql_end']=budget.inspect()['automatic'];http.close();(OUT/'owner-behavior-final.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
