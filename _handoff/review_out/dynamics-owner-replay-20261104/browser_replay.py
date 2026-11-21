"""Real isolated Edge UI in an off-the-record context; no screenshots/CRM logs."""
import os,sys,json,time,subprocess,socket,logging
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;ROOT=Path(r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree')
sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
import httpx,websocket
from app.sql_agent.owner_local_control import control
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.core.config import get_settings
cfg=r.load_config();e.check_continuous(cfg);budget=e.registered_budget(cfg);start=budget.inspect();status=control(18004)
assert status and status['ready'] and status['loaded_code_verified']
assert status['provider_attempts']+23<=130,'BROWSER_MODEL_HEADROOM_INSUFFICIENT'
binary=Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe');assert binary.is_file()
path=OUT/'browser-replay.json';assert not path.exists(),'PRESERVE_EXISTING_EVIDENCE'
report=dict(start_utc=datetime.now(timezone.utc).isoformat(),build=status['build_id'],pid=status['pid'],scope='real UI18004; off-the-record browser; primary Groq',sql_start=start['automatic'],provider_start=status['provider_attempts'],cases=[],screenshots_saved=False,raw_rows_saved=False,owner_manual_test='PENDING',selected_model='openai/gpt-oss-120b',selected_provider='custom',retry=0)
def save():
 current=control(18004);state=budget.inspect();report.update(sql_end=state['automatic'],provider_delta=current['provider_attempts']-status['provider_attempts'],native_isolated_delta=current['native_sql_attempts']-status['native_sql_attempts'])
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
probe=socket.socket();probe.bind(('127.0.0.1',9228));probe.close()
profile=OUT/'edge-controller-profile';profile.mkdir(exist_ok=False)
proc=subprocess.Popen([str(binary),'--headless=new','--no-first-run','--no-default-browser-check','--remote-debugging-address=127.0.0.1','--remote-debugging-port=9228','--remote-allow-origins=http://127.0.0.1:9228','--user-data-dir='+str(profile),'about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
ws=None;context_id=None;seq=0;session=None
def command(method,params=None,*,page=True):
 global seq
 seq+=1;message=dict(id=seq,method=method,params=params or {})
 if page:message['sessionId']=session
 ws.send(json.dumps(message));request=seq
 while True:
  value=json.loads(ws.recv())
  if value.get('id')==request:
   if 'error' in value:raise RuntimeError('CDP_COMMAND_FAILED')
   return value.get('result',{})
def evaluate(expression):
 value=command('Runtime.evaluate',dict(expression=expression,returnByValue=True,awaitPromise=True))
 if 'exceptionDetails' in value:raise RuntimeError('UI_EVALUATION_FAILED')
 return value.get('result',{}).get('value')
def trace_result(identifier):
 events=[]
 for p in Path(status['log_path']).parent.glob('owner-trace*.jsonl'):
  for line in p.read_text(encoding='utf-8').splitlines():
   d=json.loads(line)
   if d.get('trace_id')==identifier and d.get('build_id')==status['build_id']:events.append(d)
 finish=next((d for d in events if d['event']=='request_finished'),{})
 return dict(status=finish.get('status'),reason=finish.get('reason'),code=finish.get('code'),sql=finish.get('native_sql_attempts'),
  done_count=sum(d.get('done_count',0) for d in events if d['event']=='sse_terminal' and d.get('status')=='done'),
  executed=[{k:d[k] for k in ('provider','model','status_code') if k in d} for d in events if d['event']=='provider_transport_completed'])
questions=['سلام','تیکت های باز رو لیست کن','اولی چیه؟','اولی را توضیح بده','برای درست کردنش در داینامیکس باید چیکار کنم؟','چقدر طول میکشه تا این رو درستش کنم؟','شماره های شرکت ساتین رو بده','مشتری','شماره یی که برای مدیر ساتین هست را بده','تیکت های ساتین رو نشون بده','مشتری','تیکت های ساتین','مشتری','چندتا از تیکت هاش بازه؟','مشتری','اخریش چی بود؟؟','شیخی چند تیکت جواب داده؟']
try:
 deadline=time.monotonic()+25
 with httpx.Client(trust_env=False,timeout=5) as http:
  while True:
   try:address=http.get('http://127.0.0.1:9228/json/version').json()['webSocketDebuggerUrl'];break
   except Exception:
    if time.monotonic()>deadline:raise RuntimeError('HEADLESS_BROWSER_NOT_READY')
    time.sleep(.5)
 ws=websocket.create_connection(address,origin='http://127.0.0.1:9228',http_no_proxy=['127.0.0.1'],timeout=15)
 context_id=command('Target.createBrowserContext',page=False)['browserContextId']
 target=command('Target.createTarget',dict(url='about:blank',browserContextId=context_id),page=False)['targetId']
 session=command('Target.attachToTarget',dict(targetId=target,flatten=True),page=False)['sessionId']
 command('Runtime.enable');command('Network.enable');command('Network.setCacheDisabled',dict(cacheDisabled=True));command('Page.enable')
 bootstrap=control(18004,'bootstrap');assert bootstrap and bootstrap.get('bootstrap')
 command('Page.navigate',dict(url='http://127.0.0.1:18004/#owner-bootstrap='+bootstrap['bootstrap']));bootstrap.clear()
 deadline=time.monotonic()+30
 while not evaluate("Boolean(document.querySelector('textarea'))"):
  if time.monotonic()>deadline:raise RuntimeError('UI_OWNER_LOGIN_NOT_READY')
  time.sleep(.3)
 for turn,question in enumerate(questions,1):
  e.check_continuous(cfg);current=control(18004);assert current['build_id']==status['build_id'] and current['provider_attempts']<130
  time.sleep(20)
  before=evaluate("document.querySelectorAll('.message.assistant').length")
  expression="""(() => {const ta=document.querySelector('textarea');Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(ta,Q);ta.dispatchEvent(new Event('input',{bubbles:true}));return true})()""".replace('Q',json.dumps(question))
  evaluate(expression);time.sleep(.2)
  evaluate("(() => {const b=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='ارسال');if(!b||b.disabled)throw Error('SEND_DISABLED');b.click();return true})()")
  deadline=time.monotonic()+100;dom=None
  while time.monotonic()<deadline:
   dom=evaluate("""(() => {const cards=[...document.querySelectorAll('.message.assistant')];const c=cards.at(-1);if(!c)return null;const id=c.querySelector('[data-testid=trace-id]')?.textContent.match(/[a-f0-9]{12}/)?.[0];const rt=c.querySelector('[data-testid=response-runtime]')?.textContent||'';return {count:cards.length,trace:id,build:rt.match(/[a-f0-9]{16}/)?.[0],port:rt.includes('18004'),error:Boolean(c.querySelector('.error-box')),rows:c.querySelectorAll('tbody tr').length,options:[...c.querySelectorAll('button')].map(b=>b.textContent.trim()).filter(t=>['مشتری','مالک','نام رکورد'].includes(t))}})()""")
   if dom and dom['count']>before and dom.get('trace') and dom.get('build'):break
   time.sleep(.4)
  if not dom or dom['count']<=before or not dom.get('build'):raise RuntimeError('UI_TURN_DID_NOT_SETTLE')
  witness=trace_result(dom['trace'])
  case=dict(turn=turn,variant='original',question_template=question.replace('ساتین','{customer}').replace('شیخی','{person}'),layer='real_headless_UI',**dom,**witness,result='FAIL')
  report['cases'].append(case);save()
  ok=not dom['error'] and dom['build']==status['build_id'] and dom['port'] and witness['done_count']==1
  if turn in (9,17):ok=ok and witness['status']=='unsupported'
  else:ok=ok and witness['status'] in ('done','clarify')
  if turn in (2,3,4,10,12):ok=ok and dom['rows']>0 and witness['status']=='done'
  if turn in (10,12):ok=ok and not dom['options']
  if turn in (11,13):ok=ok and witness['status']=='clarify' and not dom['options']
  case['result']='BLOCKED' if ok and turn==17 else 'PASS' if ok else 'FAIL';save();print(json.dumps(dict(turn=turn,result=case['result'],status=witness['status'])),flush=True)
  if not ok:raise RuntimeError('REAL_UI_ACCEPTANCE_FAILED')
 report['result']='HEADLESS_OWNER_CHAIN_COMPLETE_MANUAL_OWNER_PENDING'
except Exception as exc:
 code=str(exc);report.update(result='NOT_RUN' if not report['cases'] else 'STOPPED',stop_code=code if code.isupper() and len(code)<80 else type(exc).__name__)
finally:
 if ws:
  try:
   if context_id:command('Target.disposeBrowserContext',dict(browserContextId=context_id),page=False)
   command('Browser.close',page=False)
  except Exception:pass
  ws.close()
 save();print(json.dumps(dict(result=report.get('result'),cases=len(report['cases']),stop_code=report.get('stop_code'))),flush=True)
