"""Owner-interactive live acceptance, official setup/runtime, no raw data output.

Not a scratch script. Before running, review the final metadata review and the
offline gate. This script never supplies owner confirmation itself. All actual
SQL, including its independent references, uses one durable 50+10 budget.
"""
import argparse,hashlib,json,logging,pathlib,re,sys,threading,time,webbrowser
from datetime import datetime,timezone
ROOT=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
OUT=pathlib.Path(__file__).resolve().parent
SOURCE_STAMP=OUT/'smoke-freeze-20261102/stamp.json'
sys.path.insert(0,str(ROOT/'backend'));sys.dont_write_bytecode=True
logging.disable(logging.CRITICAL)
PRIVATE_SENDS=[]  # Ephemeral comparison only; never serialized or printed.


def sql_shape(sql):
    import sqlglot
    from sqlglot import exp
    try:
        tree=sqlglot.parse_one(sql,read='tsql')
        tree=tree.transform(lambda n:exp.Literal.string('MASKED') if isinstance(n,exp.National) or
            isinstance(n,exp.Literal) and n.is_string else n)
        return tree.sql(dialect='tsql')
    except Exception:return 'UNPARSED_SQL_REDACTED'


class AuditCursor:
    def __init__(self,native,records):self.native,self.records=native,records
    def execute(self,sql,*params):
        from app.sql_agent.sql_budget import _CATEGORY
        values=params[0] if len(params)==1 and isinstance(params[0],(tuple,list)) else params
        item=dict(sql=sql_shape(sql),params=[dict(type=type(v).__name__,value='MASKED') for v in values],
                  category=_CATEGORY.get(),native_error=False)
        self.records.append(item)
        PRIVATE_SENDS.append((sql,tuple(values)))
        try:self.native.execute(sql,*params)
        except Exception:item['native_error']=True;raise
        return self
    def __getattr__(self,name):return getattr(self.native,name)


class AuditConnection:
    def __init__(self,native,records):self.native,self.records=native,records
    @property
    def timeout(self):return self.native.timeout
    @timeout.setter
    def timeout(self,value):self.native.timeout=value
    def cursor(self):return AuditCursor(self.native.cursor(),self.records)
    def close(self):self.native.close()
    def __getattr__(self,name):return getattr(self.native,name)


def verify_source():
    stamp=json.loads(SOURCE_STAMP.read_text())
    if not stamp.get('source_unchanged'):raise RuntimeError('OFFLINE_SOURCE_NOT_SEALED')
    for name,sha in stamp['source_hashes'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=sha:raise RuntimeError('SOURCE_CHANGED')


def start_server(app):
    import uvicorn,httpx
    from run_owner_pilot import loopback_listener
    listener=loopback_listener(18001)
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=18001,workers=1,
        proxy_headers=False,access_log=False,log_config=None))
    thread=threading.Thread(target=server.run,kwargs=dict(sockets=[listener]),daemon=True);thread.start()
    with httpx.Client(trust_env=False,timeout=2) as client:
        for _ in range(100):
            if not thread.is_alive():break
            try:
                response=client.get('http://127.0.0.1:18001/api/local-owner/ready')
                if response.status_code==200 and response.json().get('ready') is True:return server,thread,listener
            except Exception:pass
            time.sleep(.1)
    server.should_exit=True;thread.join(10);listener.close();raise RuntimeError('READINESS_FAILED')


def stop_server(app,server,thread,listener):
    app.state.owner_sessions.close();server.should_exit=True;thread.join(20);listener.close()
    if thread.is_alive():raise RuntimeError('SERVER_DID_NOT_STOP')


def identifiers(result,key):
    projection=result.get('meta',{}).get('context_projection',{})
    return [next(str(v).lower() for k,v in row.items() if k==key or projection.get(k)==key)
            for row in (result.get('table') or {}).get('rows',[])]


class Acceptance:
    def __init__(self,app,client,profile,report):
        import httpx
        from app.core.container import get_container
        self.app,self.client,self.profile,self.report=app,client,profile,report
        self.service=app.dependency_overrides[get_container]().chat_service
        self.principal=app.state.owner_sessions.principal
        self.snapshot,blocked=self.service._sql_agent_sources('live-reference','reference',access_grant=self.principal.sql_grant)
        if blocked is not None:raise RuntimeError('REFERENCE_SCOPE_BLOCKED')
        self.http=httpx.Client(base_url='http://127.0.0.1:18001',trust_env=False,timeout=120,
            headers={'Origin':'http://127.0.0.1:18001'})
        token=app.state.owner_sessions.issue_bootstrap()
        response=self.http.post('/api/local-owner/bootstrap',json={'bootstrap':token});token=None
        if response.status_code!=200:raise RuntimeError('BOOTSTRAP_FAILED')

    def save(self):
        self.report['budget']=self.client.metrics()
        (OUT/getattr(self,'result_name','live-stage2-results.json')).write_text(json.dumps(self.report,ensure_ascii=False,indent=2),encoding='utf-8')

    def reference(self,sql,params=(),*,category='reference'):
        from app.sql_agent.catalog import require_pilot_data_access
        from app.sql_agent.validator import validate_and_bound
        from app.sql_agent.executor import SqlExecutor
        from app.sql_agent.semantic_catalog import execute_authorized
        from app.sql_agent.sql_budget import sql_category
        verify_source();require_pilot_data_access(self.snapshot)
        bounded=validate_and_bound(sql,snapshot=self.snapshot,max_rows=20,max_length=12000)
        with sql_category(category):
            result=execute_authorized(SqlExecutor(self.client._settings,client=self.client),self.snapshot,bounded,list(params))
        if not result.ok:raise RuntimeError('REFERENCE_EXECUTION_FAILED')
        if result.truncated:raise RuntimeError('REFERENCE_TRUNCATED')
        self.report['sql_reference_successes']=self.report.get('sql_reference_successes',0)+1
        return result.rows

    def ask(self,label,question,*,stream=False,sid=None):
        verify_source();before=self.client.budget.inspect();started=time.perf_counter()
        payload=dict(question=question,provider_mode=self.profile['provider'],model=self.profile['model'],
                     connection_id=self.profile['id'],date_filter='all')
        if sid:payload['session_id']=sid
        self.report['layers']['HTTP_SSE' if stream else 'HTTP_Normal']='attempted'
        if stream:
            events=[];first_payload=None;done_at=None
            with self.http.stream('POST','/api/chat/stream',json=payload) as response:
                if response.status_code!=200:raise RuntimeError('SSE_HTTP_FAILED')
                for line in response.iter_lines():
                    if not line.startswith('data: '):continue
                    item=json.loads(line[6:]);events.append(item)
                    if item.get('type') in ('token','chunk') and first_payload is None:first_payload=time.perf_counter()
                    if item.get('type')=='done':done_at=time.perf_counter()
            if sum(e.get('type')=='done' for e in events)!=1:raise RuntimeError('SSE_TERMINAL_INVALID')
            result=next(e for e in events if e.get('type')=='meta')
            result={**result,'answer':''.join(e.get('content','') for e in events if e.get('type') in ('token','chunk'))}
            progressive=first_payload is not None and done_at is not None and first_payload<done_at
        else:
            response=self.http.post('/api/chat',json=payload)
            if response.status_code!=200:raise RuntimeError('NORMAL_HTTP_FAILED')
            result=response.json();progressive=None
        after=self.client.budget.inspect();meta=result.get('meta',{})
        record=dict(label=label,layer='HTTP_SSE' if stream else 'HTTP_Normal',status=meta.get('status'),
            sql_attempts=sum(after['attempts'].values())-sum(before['attempts'].values()),
            response_rows=len((result.get('table') or {}).get('rows',[])),
            elapsed_seconds=round(time.perf_counter()-started,3),progressive=progressive,match=None)
        for key in ('code','reason'):
            value=meta.get(key)
            if isinstance(value,str) and re.fullmatch('[A-Za-z0-9_]{1,100}',value):record[key]=value
        self.report['cases'].append(record);self.save()
        self.report['layers']['HTTP_SSE' if stream else 'HTTP_Normal']='observed_response'
        if meta.get('status')!='done':raise RuntimeError('PRODUCT_NOT_DONE')
        if stream and not progressive:raise RuntimeError('SSE_NOT_PROGRESSIVE')
        return result,record

    def metadata(self):
        from app.core.text_normalization import normalize_text
        codes=self.snapshot.entity_codes
        sql=('SELECT TOP 20 [ObjectTypeCode],[AttributeName],[AttributeValue],[Value],[LangId] FROM [dbo].[StringMapBase] '
             'WHERE [LangId]=? AND (([ObjectTypeCode]=? AND [AttributeName] IN (?,?)) OR '
             '([ObjectTypeCode]=? AND [AttributeName]=?)) '
             'ORDER BY [ObjectTypeCode],[AttributeName],[AttributeValue],[StringMapId]')
        rows=self.reference(sql,[1065,codes['incident'],'statecode','prioritycode',
                                 codes['lead'],'statecode'],category='metadata')
        for entity,column in (('incident','StateCode'),('incident','PriorityCode'),
                              ('lead','StateCode')):
            info=self.snapshot.sources[entity].get('option_values',{}).get(column,{})
            observed={(int(r['AttributeValue']),normalize_text(r['Value'])) for r in rows
                      if r['ObjectTypeCode']==codes[entity] and str(r['AttributeName']).lower()==column.lower()}
            expected={(v['value'],normalize_text(v['label'])) for v in info.get('values',())}
            if not expected or not expected<=observed:raise RuntimeError('TENANT_METADATA_NOT_RECONFIRMED')
        self.report['tenant_metadata']='reconfirmed_in_same_readonly_scope';self.save()

    def customer_chain(self):
        from app.sql_agent.incident_states import resolve
        from app.sql_agent.incident_natural import policy_for
        spec=self.snapshot.sources['incident'];opened=resolve(spec,{'open'})
        edge=next(r for r in self.snapshot.relationships if r['name']=='incident_customer_account')
        customer_type=int(edge['polymorphic']['to_type_value'])
        recent=self.reference('SELECT TOP 20 [CustomerId],[CustomerIdType],[StateCode],[CreatedOn],[IncidentId] '
            'FROM [dbo].[Incident] WHERE [CustomerIdType]=? ORDER BY [CreatedOn] DESC,[IncidentId] DESC',[customer_type],category='lookup')
        grouped={}
        for row in recent:
            if row['CustomerId']:grouped.setdefault(str(row['CustomerId']).lower(),[]).append(row)
        eligible=[key for key,rows in grouped.items() if sum(r['StateCode'] in opened for r in rows)>=2 and
                  any(r['StateCode'] not in opened for r in rows)]
        if not eligible:
            self.report['customer_data']='no_eligible_customer_in_one_bounded_20_ticket_sample';self.save();return False
        customer=eligible[0]
        account=self.reference('SELECT TOP 2 [AccountId],[Name] FROM [dbo].[Account] WHERE [AccountId]=? ORDER BY [AccountId]',[customer],category='lookup')
        if len(account)!=1 or not account[0]['Name'] or any(c in account[0]['Name'] for c in '«»"\n\r\x00'):
            raise RuntimeError('CUSTOMER_LOOKUP_NOT_USABLE')
        question='تعداد تیکتهای شرکت «'+account[0]['Name']+'»'
        counts=self.reference('SELECT [StateCode],COUNT_BIG(*) AS [n] FROM [dbo].[Incident] '
            'WHERE [CustomerId]=? AND [CustomerIdType]=? GROUP BY [StateCode]',[customer,customer_type])
        total=sum(r['n'] for r in counts)
        chronological=self.reference('SELECT TOP 10 [IncidentId] FROM [dbo].[Incident] WHERE [CustomerId]=? AND [CustomerIdType]=? '
            'AND [StateCode] IN ('+','.join('?' for _ in opened)+') ORDER BY [CreatedOn] DESC,[IncidentId] DESC',
            [customer,customer_type,*opened])
        chronological_ids=[str(row['IncidentId']).lower() for row in chronological]
        priority=policy_for(self.snapshot)['priority_values']
        order='CASE [PriorityCode] '+''.join('WHEN ? THEN '+str(i)+' ' for i in range(len(priority)))+'ELSE 3 END, [CreatedOn] DESC,[IncidentId] DESC'
        expected=self.reference('SELECT TOP 10 [IncidentId] FROM [dbo].[Incident] WHERE [CustomerId]=? AND [CustomerIdType]=? '
            'AND [StateCode] IN ('+','.join('?' for _ in opened)+') ORDER BY '+order,[customer,customer_type,*opened,*priority])
        expected_ids=[str(r['IncidentId']).lower() for r in expected]
        if len(expected_ids)<2:raise RuntimeError('SECOND_OPEN_ROW_NO_LONGER_AVAILABLE')
        note=self.reference('SELECT TOP 1 [AnnotationId],[Subject],[NoteText],[CreatedOn],[IsDocument] FROM [dbo].[AnnotationBase] '
            'WHERE [ObjectId]=? AND [ObjectTypeCode]=? ORDER BY [CreatedOn] DESC,[AnnotationId] DESC',
            [expected_ids[1],self.snapshot.entity_codes['incident']])
        normal_state=None
        for streaming in (False,True):
            result,record=self.ask('Case29_customer_count',question,stream=streaming)
            record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[customer,customer_type]
            record['match']=result['table']['rows']==[{'total_count':total}]
            if not record['match'] or not record['parameter_scope_verified']:raise RuntimeError('CUSTOMER_COUNT_MISMATCH')
            sid=result['session_id']
            result,record=self.ask('Case29_list_after_count','لیست کن',stream=streaming,sid=sid)
            record['match']=len(result['table']['rows'])==min(total,10)
            if not record['match']:raise RuntimeError('CUSTOMER_LIST_MISMATCH')
            result,record=self.ask('Case28_only_open','فقط بازها',stream=streaming,sid=sid)
            record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[customer,customer_type,*opened]
            record['state_predicate_in_native_sql']='[StateCode] IN (' in PRIVATE_SENDS[-1][0]
            record['match']=identifiers(result,'IncidentId')==chronological_ids
            if not record['match'] or not record['parameter_scope_verified'] or not record['state_predicate_in_native_sql']:
                raise RuntimeError('OPEN_SCOPE_MISMATCH')
            result,record=self.ask('priority_sort','براساس اولویت مرتب کن',stream=streaming,sid=sid)
            record['match']=identifiers(result,'IncidentId')==expected_ids
            if not record['match']:raise RuntimeError('PRIORITY_ORDER_MISMATCH')
            result,record=self.ask('row2','ردیف دوم را توضیح بده',stream=streaming,sid=sid)
            record['match']=identifiers(result,'IncidentId')==expected_ids[1:2]
            if not record['match']:raise RuntimeError('ROW_REFERENCE_MISMATCH')
            result,record=self.ask('latest_note','آخرین یادداشتش چیست؟',stream=streaming,sid=sid)
            record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[expected_ids[1],self.snapshot.entity_codes['incident']]
            record['match']=(result.get('table') or {}).get('rows',[])==note
            context=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
            record['reference_preserved']=context['row_reference']['row_ids']==expected_ids
            record['current_index']=context['current_record']['index']
            if not record['match'] or not record['reference_preserved'] or record['current_index']!=1 or not record['parameter_scope_verified']:
                raise RuntimeError('NOTE_OR_CONTEXT_MISMATCH')
            if not streaming:normal_state=(sid,context)
            elif self.service.session_store.get_conversation_context(normal_state[0])['dialogue_v1']!=normal_state[1]:
                raise RuntimeError('NORMAL_SSE_ISOLATION_FAILED')
            self.save()
        return True

    def sales(self):
        from app.sql_agent.semantic_request import parse_request
        lead=self.reference('SELECT [StateCode],COUNT_BIG(*) AS [n] FROM [dbo].[LeadBase] GROUP BY [StateCode]')
        for label,question,data in (('lead_open','تعداد سرنخهای باز',lead),):
            request=parse_request(question,self.snapshot)
            expected=sum(row['n'] for row in data if all(row[p.column] in p.values for p in request.predicates))
            result,record=self.ask(label,question)
            record['match']=result['table']['rows']==[{'total_count':expected}]
            if not record['match']:raise RuntimeError('SALES_COUNT_MISMATCH')
            self.save()

    def resume_customer_smoke(self):
        """Same approved tools; fit the remaining grant without repeating Lead.

        One bounded discovery, normal/SSE count parity, then the normal chain.
        Independent count, priority-order and note references remain real SQL.
        """
        from app.sql_agent.incident_states import resolve
        from app.sql_agent.incident_natural import policy_for
        opened=resolve(self.snapshot.sources['incident'],{'open'})
        edge=next(r for r in self.snapshot.relationships if r['name']=='incident_customer_account')
        ctype=int(edge['polymorphic']['to_type_value'])
        rows=self.reference('SELECT TOP 20 [CustomerId],[CustomerIdName],[StateCode],[CreatedOn],[IncidentId] '
            'FROM [dbo].[Incident] WHERE [CustomerIdType]=? ORDER BY [CreatedOn] DESC,[IncidentId] DESC',[ctype],category='lookup')
        groups={}
        for row in rows:
            if row['CustomerId']:groups.setdefault(str(row['CustomerId']).lower(),[]).append(row)
        eligible=[(key,group) for key,group in groups.items() if sum(r['StateCode'] in opened for r in group)>=2
                  and any(r['StateCode'] not in opened for r in group)]
        if not eligible:
            self.report['customer_data']='no_eligible_customer_in_one_bounded_20_ticket_sample';self.save();return False
        customer,group=eligible[0];names={r['CustomerIdName'] for r in group if r['CustomerIdName']}
        if len(names)!=1:raise RuntimeError('CUSTOMER_NAME_NOT_UNAMBIGUOUS')
        name=next(iter(names))
        if any(c in name for c in '«»"\n\r\x00'):raise RuntimeError('CUSTOMER_NAME_NOT_USABLE')
        question='تعداد تیکتهای شرکت «'+name+'»'
        counts=self.reference('SELECT [StateCode],COUNT_BIG(*) AS [n] FROM [dbo].[Incident] '
            'WHERE [CustomerId]=? AND [CustomerIdType]=? GROUP BY [StateCode]',[customer,ctype])
        total=sum(r['n'] for r in counts);open_count=sum(r['n'] for r in counts if r['StateCode'] in opened)
        normal=None
        for streaming in (False,True):
            result,record=self.ask('Case29_customer_count',question,stream=streaming)
            record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[customer,ctype]
            record['match']=result['table']['rows']==[{'total_count':total}]
            if not record['match'] or not record['parameter_scope_verified']:raise RuntimeError('CUSTOMER_COUNT_MISMATCH')
            if not streaming:normal=result
            else:record['normal_sse_count_parity']=result['table']['rows']==normal['table']['rows']
            self.save()
        sid=normal['session_id']
        result,record=self.ask('Case28_only_open','فقط بازها',sid=sid)
        native,params=PRIVATE_SENDS[-1]
        record['parameter_scope_verified']=list(params)==[customer,ctype,*opened]
        record['state_predicate_in_native_sql']='[StateCode] IN (' in native
        record['bounded_order_verified']='TOP 10' in native and 'ORDER BY [CreatedOn] DESC, [IncidentId] DESC' in native
        record['match']=len(result['table']['rows'])==min(open_count,10)
        record['independent_count_verified']=True
        if not all(record[k] for k in ('parameter_scope_verified','state_predicate_in_native_sql','bounded_order_verified','match')):
            raise RuntimeError('OPEN_SCOPE_MISMATCH')
        priority=policy_for(self.snapshot)['priority_values']
        # Separate reference SQL, not the product query or its returned IDs.
        order='CASE [PriorityCode] '+''.join('WHEN ? THEN '+str(i)+' ' for i in range(len(priority)))+'ELSE 3 END, [CreatedOn] DESC,[IncidentId] DESC'
        expected=self.reference('SELECT TOP 10 [IncidentId] FROM [dbo].[Incident] WHERE [CustomerId]=? AND [CustomerIdType]=? '
            'AND [StateCode] IN ('+','.join('?' for _ in opened)+') ORDER BY '+order,[customer,ctype,*opened,*priority])
        expected_ids=[str(r['IncidentId']).lower() for r in expected]
        if len(expected_ids)<2:
            self.report['customer_data']='second_open_row_no_longer_available';self.save();return False
        result,record=self.ask('priority_sort','براساس اولویت مرتب کن',sid=sid)
        record['match']=identifiers(result,'IncidentId')==expected_ids
        record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[customer,ctype,*opened]
        if not record['match'] or not record['parameter_scope_verified']:raise RuntimeError('PRIORITY_ORDER_MISMATCH')
        result,record=self.ask('row2','ردیف دوم را توضیح بده',sid=sid)
        record['match']=identifiers(result,'IncidentId')==expected_ids[1:2]
        if not record['match']:raise RuntimeError('ROW_REFERENCE_MISMATCH')
        note=self.reference('SELECT TOP 1 [AnnotationId],[Subject],[NoteText],[CreatedOn],[IsDocument] FROM [dbo].[AnnotationBase] '
            'WHERE [ObjectId]=? AND [ObjectTypeCode]=? ORDER BY [CreatedOn] DESC,[AnnotationId] DESC',
            [expected_ids[1],self.snapshot.entity_codes['incident']])
        result,record=self.ask('latest_note','آخرین یادداشتش چیست؟',sid=sid)
        record['parameter_scope_verified']=list(PRIVATE_SENDS[-1][1])==[expected_ids[1],self.snapshot.entity_codes['incident']]
        record['match']=(result.get('table') or {}).get('rows',[])==note
        context=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
        record['reference_preserved']=context['row_reference']['row_ids']==expected_ids
        record['current_index']=context['current_record']['index']
        record['note_result']='present' if note else 'no_annotation'
        if not record['match'] or not record['reference_preserved'] or record['current_index']!=1 or not record['parameter_scope_verified']:
            raise RuntimeError('NOTE_OR_CONTEXT_MISMATCH')
        self.save();return True


def resume_main(review_path):
    """Resume the existing grant, never enroll/extend/reset/claim owner reserve."""
    verify_source()
    from app.sql_agent import owner_runtime
    from app.sql_agent.owner_enrollment import digest,review_document,registered_budget
    supplied=json.loads(pathlib.Path(review_path).read_text(encoding='utf-8'))
    current,_,_=review_document();config=owner_runtime.load_config()
    if (set(supplied)!={'review','review_hash'} or supplied['review_hash']!=digest(supplied['review']) or
            digest(current)!=supplied['review_hash'] or config['review_hash']!=supplied['review_hash'] or
            config['scope_hash']!=current['scope_hash']):raise RuntimeError('RESUME_REVIEW_MISMATCH')
    budget=registered_budget(config);state=budget.inspect()
    if (state['phase']!='automatic' or state['owner']!=0 or 50-state['automatic']<28):
        raise RuntimeError('INSUFFICIENT_EXISTING_AUTOMATIC_BUDGET')
    report=dict(start_utc=datetime.now(timezone.utc).isoformat(),status='running',cases=[],native_sql=[],
        registered=False,reused_registered_grant=True,authorized_from=config['authorized_from'],authorized_until=config['authorized_until'],
        scope_hash=config['scope_hash'],review_hash=config['review_hash'],owner_budget_claimed=False,
        prior_result='live-stage2-results.json',initial_automatic=state['automatic'],
        plan=dict(reconnect_preflight=13,bounded_lookup=1,product=11,reference=3,automatic_estimate=28,
                  automatic_maximum=50,owner_reserved=10,repeat_sales=False,repeat_tenant_metadata=False),
        layers=dict(HTTP_Normal='NOT_RUN',HTTP_SSE='NOT_RUN',browser='NOT_RUN',live_SQL='NOT_RUN',live_model='NOT_RUN'))
    target=OUT/'live-stage2-resume-results.json'
    (OUT/'live-stage2-resume-plan.json').write_text(json.dumps(report['plan'],indent=2))
    import pyodbc
    from app.providers.openai import OpenAIProvider
    from app.core.config import get_settings
    from urllib.parse import urlsplit
    original_connect=pyodbc.connect;original_post=OpenAIProvider._post_chat;calls=[]
    pyodbc.connect=lambda *a,**kw:AuditConnection(original_connect(*a,**kw),report['native_sql'])
    def post(provider,url,headers,payload,*a,**kw):
        from app.sql_agent.conversational_agent import SYSTEM
        messages=payload.get('messages',[])
        if (urlsplit(url).scheme!='https' or urlsplit(url).hostname!='api.groq.com' or
                payload.get('model')!='openai/gpt-oss-120b' or len(messages)!=2 or messages[0].get('content')!=SYSTEM or
                not messages[1].get('content','').startswith('CONVERSATION_REQUEST=')):
            raise RuntimeError('LIVE_MODEL_PAYLOAD_POLICY_STOP')
        outcome=dict(provider='Groq',model='openai/gpt-oss-120b',payload='closed_structural_request_no_raw_crm',response_received=False)
        calls.append(outcome)
        try:data=original_post(provider,url,headers,payload,*a,**kw)
        except Exception as exc:
            code=getattr(exc,'code',None);status=getattr(exc,'status_code',None)
            outcome['error_code']=code if isinstance(code,str) and re.fullmatch('[A-Z0-9_]{1,100}',code) else type(exc).__name__
            if type(status) is int:outcome['http_status']=status
            print('Groq request failed: '+outcome['error_code'],flush=True);raise
        outcome['response_received']=True
        if isinstance(data,dict) and isinstance(data.get('id'),str):
            outcome['request_id_hash']=hashlib.sha256(data['id'].encode()).hexdigest()[:16]
        return data
    OpenAIProvider._post_chat=post
    client=None;running=None;acceptance=None
    try:
        expiry=datetime.fromisoformat(config['authorized_until'])
        client=owner_runtime.OwnerReadOnlyClient(get_settings(),expiry,budget=budget,actor='automatic')
        app=owner_runtime.build_runtime(preflight_client=client,owns_client=False)
        report['reconnect_preflight_attempts']=client.metrics()['sql_total']-report['initial_automatic']
        if report['reconnect_preflight_attempts']!=13:raise RuntimeError('UNEXPECTED_PREFLIGHT_COST')
        running=(app,*start_server(app));report['readiness_observed']=True
        _,profile=owner_runtime.existing_profile(get_settings())
        acceptance=Acceptance(app,client,profile,report);acceptance.result_name=target.name
        passed=acceptance.resume_customer_smoke()
        report['status']='resumed_smoke_complete' if passed else 'partial_no_data'
    except Exception as exc:
        code=str(exc);report.update(status='stopped',stop_code=code if re.fullmatch('[A-Z_]{1,100}',code) else type(exc).__name__)
    finally:
        OpenAIProvider._post_chat=original_post
        report.update(model_calls=len(calls),model_responses=sum(c['response_received'] for c in calls),provider_outcomes=calls,
                      end_utc=datetime.now(timezone.utc).isoformat())
        if client:report['budget']=client.metrics()
        if report['native_sql']:report['layers']['live_SQL']='observed_native_sends'
        if calls:report['layers']['live_model']='real_transport_attempted'
        target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if report['status'] in ('resumed_smoke_complete','partial_no_data') and running:
        # Fresh ordinary browser login, same process/physical SQL connection.
        # HTTP app/session replacement is not SQL reconnect or enrollment.
        if acceptance:acceptance.http.close();acceptance=None
        stop_server(*running);running=None
        app=owner_runtime.build_runtime(preflight_client=client,owns_client=False)
        running=(app,*start_server(app))
        if client.metrics()['sql_total']!=report['budget']['sql_total']:
            stop_server(*running);client.close();raise RuntimeError('HANDOFF_SENT_UNPLANNED_SQL')
        token=running[0].state.owner_sessions.issue_bootstrap()
        opened=webbrowser.open('http://127.0.0.1:18001/#owner-bootstrap='+token);token=None
        report.update(panel_ready=True,panel_url='http://127.0.0.1:18001',browser_open_requested=bool(opened),
                      fresh_http_session_same_physical_connection=True)
        target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print('Readiness verified at http://127.0.0.1:18001; existing deadline and 50+10 limit unchanged.',flush=True)
        try:
            while running[2].is_alive():time.sleep(.5)
        except KeyboardInterrupt:pass
    if acceptance:acceptance.http.close()
    if running:stop_server(*running)
    if client:client.close()
    pyodbc.connect=original_connect
    print('Sanitized continuation result saved; the earlier live result is preserved.',flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--review',required=True)
    parser.add_argument('--resume-reviewed',action='store_true');args=parser.parse_args()
    if args.resume_reviewed:return resume_main(args.review)
    if not sys.stdin.isatty():raise RuntimeError('INTERACTIVE_OWNER_ACTION_REQUIRED')
    verify_source()
    review=json.loads(pathlib.Path(args.review).read_text(encoding='utf-8'))
    from app.sql_agent.owner_enrollment import confirmation_for,digest
    if (set(review)!={'review','review_hash'} or review['review_hash']!=digest(review['review'])):
        raise RuntimeError('INVALID_ENROLLMENT_REVIEW')
    print('Review the exact metadata, account, policy and 50+10 limit in: '+str(pathlib.Path(args.review)),flush=True)
    print('Only the owner may type: '+confirmation_for(review['review_hash']),flush=True)
    confirmation=input().strip()
    if confirmation!=confirmation_for(review['review_hash']):
        raise PermissionError('OWNER_CONFIRMATION_NOT_ACCEPTED')
    verify_source()  # Recheck after the owner's interactive wait, before any write.
    import pyodbc
    original_connect=pyodbc.connect;native=[]
    pyodbc.connect=lambda *a,**kw:AuditConnection(original_connect(*a,**kw),native)
    report=dict(start_utc=datetime.now(timezone.utc).isoformat(),status='running',cases=[],native_sql=native,
        layers=dict(HTTP_Normal='NOT_RUN',HTTP_SSE='NOT_RUN',browser='NOT_RUN',live_SQL='NOT_RUN',live_model='NOT_RUN'),
        owner_budget_claimed=False,plan=dict(preflight=13,metadata=1,bounded_customer_lookup=2,
            customer_product_normal_sse=22,customer_references=4,sales_product_normal=1,sales_references=1,
            automatic_estimate=44,automatic_maximum=50,owner_reserved=10,
            reconnect_requires_full_permission_preflight=True),registered=False)
    (OUT/'live-stage2-plan.json').write_text(json.dumps(report['plan'],indent=2))
    from app.sql_agent import owner_runtime
    from app.providers.openai import OpenAIProvider
    original_post=OpenAIProvider._post_chat;calls=[]
    def post(provider,url,headers,payload,*a,**kw):
        from urllib.parse import urlsplit
        from app.sql_agent.conversational_agent import SYSTEM
        messages=payload.get('messages',[])
        if (urlsplit(url).scheme!='https' or urlsplit(url).hostname!='api.groq.com' or len(messages)!=2 or
                messages[0].get('content')!=SYSTEM or not messages[1].get('content','').startswith('CONVERSATION_REQUEST=')):
            raise RuntimeError('LIVE_MODEL_PAYLOAD_POLICY_STOP')
        outcome=dict(provider='Groq',payload='closed_structural_request_no_raw_crm',response_received=False)
        calls.append(outcome)
        try:data=original_post(provider,url,headers,payload,*a,**kw)
        except Exception as exc:
            code=getattr(exc,'code',None);status=getattr(exc,'status_code',None)
            outcome['error_code']=code if isinstance(code,str) and re.fullmatch('[A-Z0-9_]{1,100}',code) else type(exc).__name__
            if type(status) is int:outcome['http_status']=status
            print('Groq request failed: '+outcome['error_code']+((' HTTP '+str(status)) if type(status) is int else ''),flush=True)
            raise
        outcome['response_received']=True
        if isinstance(data,dict) and isinstance(data.get('id'),str):
            outcome['request_id_hash']=hashlib.sha256(data['id'].encode()).hexdigest()[:16]
        return data
    OpenAIProvider._post_chat=post
    client=None;running=None;acceptance=None
    try:
        config,client=owner_runtime.setup_config(review=args.review,confirmation=confirmation,keep_client=True)
        confirmation=None;report.update(registered=True,authorized_from=config['authorized_from'],authorized_until=config['authorized_until'],scope_hash=config['scope_hash'])
        # Automated work cannot consume owner-reserved attempts even if the
        # owner claims handoff while an HTTP/model request is still in flight.
        client.actor='automatic';client._cached_connection.actor='automatic'
        app=owner_runtime.build_runtime(preflight_client=client,owns_client=False)
        running=(app,*start_server(app))
        from app.core.config import get_settings
        _,profile=owner_runtime.existing_profile(get_settings())
        acceptance=Acceptance(app,client,profile,report)
        acceptance.metadata()
        errors=[];customer_done=False
        try:customer_done=acceptance.customer_chain()
        except Exception as exc:errors.append(dict(section='customer_chain',error_class=type(exc).__name__))
        try:acceptance.sales()
        except Exception as exc:errors.append(dict(section='sales',error_class=type(exc).__name__))
        report['errors']=errors
        report['status']='automated_acceptance_complete' if customer_done and not errors else 'partial_no_data' if not errors else 'partial_with_errors'
        report['layers'].update(HTTP_Normal='observed',HTTP_SSE='observed' if any(r['layer']=='HTTP_SSE' for r in report['cases']) else 'NOT_RUN',
                               live_SQL='observed',live_model='observed' if calls else 'NOT_RUN')
    except Exception as exc:
        report.update(status='stopped',stop_code=str(exc) if re.fullmatch('[A-Z_]{1,100}',str(exc)) else type(exc).__name__)
    finally:
        OpenAIProvider._post_chat=original_post
        report['model_calls']=len(calls)
        report['model_responses']=sum(c['response_received'] for c in calls)
        report['provider_outcomes']=calls
        if native:report['layers']['live_SQL']='observed_native_sends'
        if calls:report['layers']['live_model']='real_transport_attempted'
        if acceptance:acceptance.http.close()
        if running:stop_server(*running);running=None
        if client:report['budget']=client.metrics()
        report['end_utc']=datetime.now(timezone.utc).isoformat()
        (OUT/'live-stage2-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    if client and report['status'] in ('automated_acceptance_complete','partial_no_data'):
        verify_source()
        client.actor='runtime';client._cached_connection.actor='runtime'
        # Fresh ordinary owner login; same verified physical connection and
        # unchanged budget/deadline. Old HTTP credentials were revoked above.
        app=owner_runtime.build_runtime(preflight_client=client,owns_client=False)
        running=(app,*start_server(app))
        token=app.state.owner_sessions.issue_bootstrap()
        opened=webbrowser.open('http://127.0.0.1:18001/#owner-bootstrap='+token);token=None
        report.update(panel_ready=True,browser_open_requested=bool(opened),panel_url='http://127.0.0.1:18001')
        (OUT/'live-stage2-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print('Owner panel readiness verified at http://127.0.0.1:18001. SQL keeps its fixed deadline and durable quota.',flush=True)
        print('To claim the reserved ten attempts, use launcher.bat --claim-owner-reserve in a second owner terminal; no renewal occurs.',flush=True)
        try:
            while running[2].is_alive():
                updated=client.metrics()
                if updated!=report['budget']:
                    report['budget']=updated
                    report['owner_budget_claimed']=updated.get('sql_budget_phase')=='owner'
                    (OUT/'live-stage2-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
                time.sleep(.5)
        except KeyboardInterrupt:pass
        finally:stop_server(*running)
    if client:client.close()
    pyodbc.connect=original_connect
    print('Sanitized result written; no raw CRM response, note, ID, cookie or credential was saved.',flush=True)


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
    except Exception:print('Acceptance did not complete; no success is asserted.',flush=True);raise SystemExit(1)
