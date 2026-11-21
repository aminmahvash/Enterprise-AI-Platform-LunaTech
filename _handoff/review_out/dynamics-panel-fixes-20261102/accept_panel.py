"""Real authenticated HTTP acceptance around the unchanged owner launcher.
No enrollment, grant changes, new endpoints, printed tokens or CRM records.
"""
import contextlib,hashlib,io,json,logging,os,pathlib,re,runpy,sys,threading
from datetime import datetime,timezone
ROOT=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');OUT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'backend'));sys.dont_write_bytecode=True;logging.disable(logging.CRITICAL)
OLD=runpy.run_path(str(ROOT.parent/'review_out/dynamics-stage2-20261101/owner_stage2_live_acceptance.py'),run_name='acceptance_helpers')
Base=OLD['Acceptance'];PRIVATE=OLD['PRIVATE_SENDS']
class Silent(io.StringIO):
    def reconfigure(self,**kwargs):pass

class Acceptance(Base):
    def save(self):
        self.report['budget']=self.client.metrics()
        (OUT/'live-results.json').write_text(json.dumps(self.report,ensure_ascii=False,indent=2),encoding='utf-8')
    def ask(self,label,question,stream=True,sid=None,expected='done'):
        OLD['verify_source']();before=self.client.budget.inspect()
        payload=dict(question=question,provider_mode=self.profile['provider'],model=self.profile['model'],connection_id=self.profile['id'],date_filter='all')
        if sid:payload['session_id']=sid
        if stream:
            events=[]
            with self.http.stream('POST','/api/chat/stream',json=payload) as response:
                if response.status_code!=200:raise RuntimeError('HTTP_SSE_REJECTED')
                for line in response.iter_lines():
                    if line.startswith('data: '):events.append(json.loads(line[6:]))
            if sum(e.get('type')=='done' for e in events)!=1:raise RuntimeError('SSE_TERMINAL_INVALID')
            result=next(e for e in events if e.get('type')=='meta')
            result={**result,'answer':''.join(e.get('content','') for e in events if e.get('type') in ('token','chunk'))}
        else:
            response=self.http.post('/api/chat',json=payload)
            if response.status_code!=200:raise RuntimeError('HTTP_NORMAL_REJECTED')
            result=response.json()
        after=self.client.budget.inspect();meta=result.get('meta',{})
        case=dict(label=label,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),
            reason=meta.get('reason'),code=meta.get('code'),sql_attempts=sum(after['attempts'].values())-sum(before['attempts'].values()),
            response_rows=len((result.get('table') or {}).get('rows',[])),llm_calls=meta.get('llm_calls'),
            request_id=meta.get('request_id'),match=None)
        self.report['cases'].append(case);self.save()
        if meta.get('status')!=expected:raise RuntimeError('UNEXPECTED_PRODUCT_STATUS')
        return result,case

def exercise(a,surname,full):
    first,case=a.ask('owner_role_pending','تعداد تیکتهای خانم '+surname,expected='clarify')
    case['match']=first['meta'].get('reason')=='role_ambiguous'
    if not case['match']:raise RuntimeError('ROLE_SLOT_NOT_PRESERVED')
    sid=first['session_id'];role,case=a.ask('owner_name_options','مالک',sid=sid,expected='clarify')
    options=role['meta'].get('name_options') or [];case['options_count']=len(options)
    case['match']=role['meta'].get('reason')=='owner_name_confirmation' and 0<len(options)<=3 and all(x in role['answer'] for x in options)
    if not case['match']:raise RuntimeError('OWNER_OPTIONS_NOT_PRESENT')
    result,case=a.ask('owner_selected_count',full,sid=sid)
    owner=PRIVATE[-1][1][0]  # RAM only; never serialized.
    reference=a.reference('SELECT COUNT_BIG(*) AS n FROM dbo.Incident WHERE OwnerId=?',[owner])
    count=reference[0]['n'];case['match']=result['table']['rows']==[{'total_count':count}]
    if not case['match']:raise RuntimeError('OWNER_COUNT_MISMATCH')
    result,case=a.ask('owner_count_normal','تعداد تیکتهای مالک «'+full+'»',stream=False)
    case['match']=result['table']['rows']==[{'total_count':count}] and list(PRIVATE[-1][1])==[owner]
    if not case['match']:raise RuntimeError('OWNER_NORMAL_MISMATCH')
    a.save()
    reference=a.reference('SELECT TOP 1 IncidentId FROM dbo.Incident ORDER BY CreatedOn DESC,IncidentId DESC')
    expected=[str(r['IncidentId']).lower() for r in reference]
    for stream in (True,False):
        result,case=a.ask('latest_ticket','آخرین تیکت',stream=stream)
        case['match']=OLD['identifiers'](result,'IncidentId')==expected
        if not case['match']:raise RuntimeError('LATEST_REFERENCE_MISMATCH')
    a.save()
    from app.sql_agent.semantic_request import parse_request
    terms=(('account','StateCode'),('opportunity','StatusCode'),('lead','StateCode'))
    predicates=[];params=[1065]
    for entity,column in terms:
        predicates.append('([ObjectTypeCode]=? AND [AttributeName]=?)')
        params += [a.snapshot.entity_codes[entity],column.lower()]
    labels=a.reference('SELECT TOP 20 ObjectTypeCode,AttributeName,AttributeValue,Value FROM dbo.StringMapBase WHERE LangId=? AND ('+
        ' OR '.join(predicates)+') ORDER BY ObjectTypeCode,AttributeName,AttributeValue,StringMapId',params,category='metadata')
    for entity,column in terms:
        seen={r['AttributeValue']:r['Value'] for r in labels if r['ObjectTypeCode']==a.snapshot.entity_codes[entity] and r['AttributeName'].lower()==column.lower()}
        expected=a.snapshot.sources[entity]['option_values'][column]
        if expected.get('status')!='observed_metadata_unambiguous' or any(seen.get(v['value'])!=v['label'] for v in expected['values']):
            raise RuntimeError('STATUS_METADATA_MISMATCH')
    a.report['status_metadata']='matched_current_StringMap';a.save()
    request=parse_request('فهرست مشتریان فعال',a.snapshot)
    codes=next(p.values for p in request.predicates if p.column=='StateCode')
    reference=a.reference('SELECT TOP 10 AccountId FROM dbo.Account WHERE StateCode IN ('+','.join('?' for _ in codes)+') ORDER BY AccountId DESC',list(codes))
    expected=[str(r['AccountId']).lower() for r in reference]
    for stream in (True,False):
        result,case=a.ask('active_accounts','فهرست مشتریان فعال',stream=stream)
        case['match']=OLD['identifiers'](result,'AccountId')==expected
        if not case['match']:raise RuntimeError('ACCOUNTS_REFERENCE_MISMATCH')
    a.save()
    state=a.client.budget.inspect()
    if 50-state['automatic']<6:
        a.report['sales']='BLOCKED_budget';a.save();return
    refs={}
    for entity,column in (('opportunity','StatusCode'),('lead','StateCode')):
        refs[entity]=a.reference('SELECT ['+column+'], COUNT_BIG(*) AS n FROM dbo.['+a.snapshot.sources[entity]['physical_name']+'] GROUP BY ['+column+']')
    for label,q in (('opportunity_total','تعداد کل فرصتهای فروش'),('lead_total','تعداد کل سرنخها'),
                    ('opportunity_won','چند فرصت فروش برنده داریم؟'),('lead_open','چند سرنخ باز داریم؟')):
        req=parse_request(q,a.snapshot)
        expected=sum(r['n'] for r in refs[req.entity] if all(r[p.column] in p.values for p in req.predicates))
        result,case=a.ask(label,q,stream=False);case['match']=result['table']['rows']==[{'total_count':expected}]
        if not case['match']:raise RuntimeError('SALES_REFERENCE_MISMATCH')
        a.save()
    a.report['customer_chain']='BLOCKED_insufficient_budget_for_independent_references';a.save()

def main():
    import run_owner_pilot as launcher,uvicorn,webbrowser,httpx,pyodbc
    from app.sql_agent import owner_runtime,owner_enrollment
    from app.core.config import get_settings
    from app.core.container import get_container
    from app.providers.openai import OpenAIProvider
    from urllib.parse import urlsplit,parse_qs
    evidence=json.loads((ROOT.parent/'review_out/dynamics-mvp-20261102/panel-final-v3/evidence.json').read_text())
    if not evidence['source_unchanged'] or any(x['exit'] for x in evidence['results']):raise RuntimeError('OFFLINE_GATE_NOT_PASSED')
    sources=evidence['source_hashes'];sources[str(pathlib.Path(__file__))]=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
    (OUT/'source-stamp.json').write_text(json.dumps(dict(source_unchanged=True,source_hashes=sources)))
    OLD['verify_source'].__globals__['SOURCE_STAMP']=OUT/'source-stamp.json';OLD['verify_source']()
    cfg=owner_runtime.load_config();budget=owner_enrollment.registered_budget(cfg);before=budget.inspect()
    if before['phase']!='automatic' or 50-before['automatic']<33:raise RuntimeError('LIVE_BUDGET_INSUFFICIENT')
    surname=os.environ.pop('PANEL_OWNER_SURNAME');full=os.environ.pop('PANEL_OWNER_FULLNAME')
    report=dict(status='running',start_utc=datetime.now(timezone.utc).isoformat(),initial_automatic=before['automatic'],
        authorized_until=cfg['authorized_until'],cases=[],native_sql=[],model_outcomes=[],browser='NOT_RUN',
        plan=dict(preflight=13,owner=7,latest=3,accounts=3,sales=6,metadata=1,new_estimate=33,owner_reserve=10))
    (OUT/'live-plan.json').write_text(json.dumps(report['plan'],indent=2))
    native_connect=pyodbc.connect;pyodbc.connect=lambda *a,**k:OLD['AuditConnection'](native_connect(*a,**k),report['native_sql'])
    client=owner_runtime.OwnerReadOnlyClient(get_settings(),datetime.fromisoformat(cfg['authorized_until']),budget=budget,actor='automatic')
    original_build=owner_runtime.build_runtime;original_server=uvicorn.Server;original_open=webbrowser.open;original_post=OpenAIProvider._post_chat
    current={};mode='accept'
    def build(port=18001,**kw):
        app=original_build(port,preflight_client=client,owns_client=False);current['app']=app;return app
    def server(*args,**kw):
        result=original_server(*args,**kw);current['server']=result;return result
    def post(provider,url,headers,payload,*a,**kw):
        if urlsplit(url).hostname!='api.groq.com' or payload.get('model')!='openai/gpt-oss-120b':raise RuntimeError('PROVIDER_CHANGED')
        item=dict(provider='Groq',model='openai/gpt-oss-120b',response_received=False);report['model_outcomes'].append(item)
        try:r=original_post(provider,url,headers,payload,*a,**kw)
        except Exception as exc:
            code=getattr(exc,'code',type(exc).__name__)
            item['code']=code if re.fullmatch('[A-Za-z0-9_]{1,100}',str(code)) else 'PROVIDER_ERROR';raise
        item['response_received']=True
        if isinstance(r,dict) and isinstance(r.get('id'),str):item['request_id_hash']=hashlib.sha256(r['id'].encode()).hexdigest()[:16]
        return r
    def opened(url,*args,**kw):
        if mode=='handoff':return original_open(url,*args,**kw)
        http=httpx.Client(base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'},trust_env=False,timeout=90)
        a=None
        try:
            token=parse_qs(urlsplit(url).fragment)['owner-bootstrap'][0]
            if http.post('/api/local-owner/bootstrap',json={'bootstrap':token}).status_code!=200:raise RuntimeError('LOGIN_FAILED')
            token=None
            a=object.__new__(Acceptance);a.app=current['app'];a.client=client;a.report=report;a.http=http
            a.service=a.app.dependency_overrides[get_container]().chat_service
            a.principal=a.app.state.owner_sessions.principal
            a.snapshot,blocked=a.service._sql_agent_sources('acceptance','reference',access_grant=a.principal.sql_grant)
            if blocked is not None:raise RuntimeError('REFERENCE_SCOPE_BLOCKED')
            _,a.profile=owner_runtime.existing_profile(get_settings())
            report['readiness']=True;exercise(a,surname,full);report['status']='acceptance_complete'
        except Exception as exc:
            text=str(exc);report.update(status='stopped',stop_code=text if re.fullmatch('[A-Z_]{1,100}',text) else type(exc).__name__)
        finally:
            report['budget']=client.metrics();report['end_utc']=datetime.now(timezone.utc).isoformat()
            (OUT/'live-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            http.close();current['server'].should_exit=True
        return True
    owner_runtime.build_runtime=build;uvicorn.Server=server;webbrowser.open=opened;OpenAIProvider._post_chat=post
    sys.argv=['run_owner_pilot']
    try:
        with contextlib.redirect_stdout(Silent()):launcher.main()
        OpenAIProvider._post_chat=original_post
        # Fresh ordinary browser login, same grant, counter and SQL connection.
        client.actor='runtime'
        if client._cached_connection is not None:client._cached_connection.actor='runtime'
        mode='handoff';report['panel_url']='http://127.0.0.1:18001'
        (OUT/'live-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        launcher.main()
    finally:
        client.close();pyodbc.connect=native_connect;OpenAIProvider._post_chat=original_post
        owner_runtime.build_runtime=original_build;uvicorn.Server=original_server;webbrowser.open=original_open

if __name__=='__main__':main()
