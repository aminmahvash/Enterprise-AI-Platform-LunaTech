
import json,sys,os
from pathlib import Path
root=Path.cwd()
sys.path.insert(0,str(root/'backend'))
os.environ['LUNATECH_OWNER_STATE_DIR']=json.loads((root.parent.parent/'dynamics-sales-b-20261104/isolated-state.json').read_text())['path']
from app.sql_agent.owner_local_control import control
import httpx
url='http://127.0.0.1:18004'
def private():
    c=httpx.Client(base_url=url,headers={'Origin':url},timeout=110,trust_env=False)
    b=control(18004,'bootstrap')
    assert b and c.post('/api/local-owner/bootstrap',json={'bootstrap':b['bootstrap']}).status_code==200
    return c

import base64,subprocess,time,sys
sys.stdout.reconfigure(encoding='utf-8')
from tempfile import TemporaryDirectory
from urllib.parse import quote
from websockets.sync.client import connect
from pathlib import Path

qbank=root.parent.parent/'dynamics-text2sql-20261110/qbank'
shots=qbank/'dashboard-shots'
shots.mkdir(exist_ok=True)
edge=Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe')
assert edge.is_file()
save_log=[]
def mark(**value):
    save_log.append(value)
    (qbank/'DELIVERY-FIX-BROWSER.json').write_text(json.dumps(save_log,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(value,ensure_ascii=False),flush=True)
with TemporaryDirectory(prefix='lunatech-dashboard-browser-',ignore_cleanup_errors=True) as loc:
    child=subprocess.Popen([str(edge),'--headless=new','--disable-gpu','--no-first-run',
                            '--disable-extensions','--no-default-browser-check','--remote-debugging-port=0',
                            '--remote-debugging-address=127.0.0.1','--user-data-dir='+loc,'about:blank'],
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        port_file=Path(loc)/'DevToolsActivePort'
        for _ in range(80):
            if port_file.exists():
                break
            if child.poll() is not None:
                raise RuntimeError('headless_start')
            time.sleep(.25)
        debug_port=int(port_file.read_text(encoding='utf-8').splitlines()[0])
        with httpx.Client(timeout=5,trust_env=False) as index:
            targets=index.get(f'http://127.0.0.1:{debug_port}/json/list').json()
        page=next(v for v in targets if v['type']=='page')
        with connect(page['webSocketDebuggerUrl'],open_timeout=5,max_size=32_000_000) as channel:
            next_id=0
            def call(method,**params):
                global next_id
                next_id+=1
                channel.send(json.dumps({'id':next_id,'method':method,'params':params}))
                for raw in channel:
                    response=json.loads(raw)
                    if response.get('id')==next_id:
                        if 'error' in response:
                            raise RuntimeError(method)
                        return response.get('result',{})
            def ev(expression):
                response=call('Runtime.evaluate',expression=expression,returnByValue=True)
                if 'exceptionDetails' in response:
                    raise RuntimeError('DOM expression failed')
                return response.get('result',{}).get('value')
            def wait(expression,seconds=45):
                for _ in range(seconds*2):
                    if answer:=ev(expression):
                        return answer
                    time.sleep(.5)
                return None
            def shot(name):
                png=call('Page.captureScreenshot',format='png',captureBeyondViewport=True,fromSurface=True)['data']
                path=shots/name
                path.write_bytes(base64.b64decode(png))
                mark(screenshot=str(path),size=path.stat().st_size)
            call('Page.enable')
            pinned=control(18004)
            assert pinned['provider']=='gemini'
            selection=json.dumps({'provider':pinned['provider'],'model':pinned['model']})
            call('Page.addScriptToEvaluateOnNewDocument',source='if(location.origin==='+json.dumps(url)+') localStorage.setItem("selectedModel",'+json.dumps(selection)+');')
            call('Emulation.setDeviceMetricsOverride',width=1480,height=1350,deviceScaleFactor=1,mobile=False)
            token=control(18004,'bootstrap')['bootstrap']
            call('Page.navigate',url=url+'/#owner-bootstrap='+quote(token,safe=''))
            del token
            assert wait("document.querySelectorAll('.dashboard-tabs [role=tab]').length === 2")
            ev("document.querySelectorAll('.dashboard-tabs [role=tab]')[1].click()")
            cards=wait("document.querySelector('.dashboard-grid .metric-line') && !document.querySelector('.owner-dashboard [role=status]') && document.querySelectorAll('.dashboard-card').length",130)
            assert cards
            errors=ev("document.querySelectorAll('.dashboard-card .dashboard-error').length")
            mark(headless='Edge',cards=cards,errors=errors,svg=ev("document.querySelectorAll('.dashboard-grid svg').length"))
            height=ev("document.querySelector('.owner-dashboard').scrollHeight")
            call('Emulation.setDeviceMetricsOverride',width=1480,height=min(3400,max(1380,height+130)),deviceScaleFactor=1,mobile=False)
            time.sleep(.5)
            dashboard_card = """Array.from(document.querySelectorAll('.dashboard-card')).find(c => c.querySelector('h2').textContent === TARGET)"""
            for title in ('فعالیت‌های کاربران','ثبت زمان پرونده‌ها'):
                card=dashboard_card.replace("TARGET",json.dumps(title))
                for window,label in (('today','امروز'),('month','این ماه')):
                    button=f"""({card}).querySelector('[aria-label="{label} به تفکیک افراد"]')"""
                    ev(f"{button}.click()")
                    rendered=wait(f"""(() => {{
                        const button={button};
                        const panel=({card}).querySelector('.dashboard-selected-period');
                        if(!panel || button.getAttribute('aria-expanded') !== 'true') return null;
                        return {{expanded:button.getAttribute('aria-expanded'),title:panel.querySelector('h3').textContent,
                                 counts:[...panel.querySelectorAll('.metric-bar-value')].map(v=>v.textContent),
                                 empty:panel.textContent.includes('موردی ثبت نشده است')}};
                    }})()""",10)
                    mark(browser='Edge',source=title,window=window,rendered=rendered)
                    assert rendered and rendered['expanded']=='true' and label in rendered['title']
                button=f"""({card}).querySelector('.dashboard-recent summary')"""
                ev(f"{button}.click()")
                count=ev(f"""({card}).querySelectorAll('.dashboard-recent[open] tbody tr').length""")
                mark(browser='Edge',source=title,recent_rows=count)
                assert count>0
            if len(sys.argv)>1 and sys.argv[1]=='chart':
                call('Emulation.setDeviceMetricsOverride',width=1480,height=1280,deviceScaleFactor=1,mobile=False)
                ev("document.querySelectorAll('.dashboard-tabs [role=tab]')[0].click()")
                assert wait("!!document.querySelector('textarea[aria-label]')")
                question='پنج مشتری برتر از نظر تیکت'
                ev("document.querySelector('textarea[aria-label]').focus()")
                call('Input.insertText',text=question)
                assert wait("Boolean(document.querySelector('button[aria-label=ارسال]:not([disabled])'))")
                ev("document.querySelector('button[aria-label=ارسال]').click()")
                observed=wait("""(() => {
                    const chart=document.querySelector('.demo-result .metric-bars');
                    if(!chart) return null;
                    return Array.from(chart.querySelectorAll('.metric-bar-value'), x=>x.textContent);
                })()""",105)
                if observed is not None:
                    table=ev("""Array.from(document.querySelectorAll('.demo-result table tbody tr'), row=>row.lastElementChild.textContent)""")
                    equality=table==observed
                    trace=ev("document.querySelector('[data-testid=trace-id] bdi')?.textContent || null")
                    mark(chart='R04',points=observed,table=table,equal=equality,trace=trace)
                    ev("document.querySelector('.demo-result').scrollIntoView({block:'center'})")
                    time.sleep(.6)
                    shot('chat-chart-edge.png')
                else:
                    mark(chart='R04',seen=False, tables=ev("document.querySelectorAll('.demo-result table').length"),
                         assistant_messages=ev("document.querySelectorAll('.message.assistant').length"),
                         response_trace=ev("document.querySelector('[data-testid=trace-id] bdi')?.textContent || null"))
    except Exception as error:
        mark(exception=type(error).__name__)
        raise
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
