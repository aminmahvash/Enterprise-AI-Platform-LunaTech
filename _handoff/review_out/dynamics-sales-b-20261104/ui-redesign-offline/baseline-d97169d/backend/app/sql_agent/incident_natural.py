"""Compile the existing Incident list contract, never arbitrary user SQL."""
import json,re,time,secrets
from app.sql_agent.semantic_catalog import seed,semantic_values
from app.sql_agent.catalog import CatalogConfigError
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display

def policy_for(snapshot):
    spec=snapshot.sources.get('incident',{})
    policy=spec.get('semantic_catalog')
    if policy:return policy
    doc=seed(snapshot)
    return {**doc['policy'],'priority_values':semantic_values(doc)[1],
        'open_values':semantic_values(doc)[0],'list_fields':doc['list_fields'],'detail_fields':doc['detail_fields']}

def order_sql(request,policy):
    if request.sort_by=='priority':
        values=policy.get('priority_values',())
        if len(values)!=3 or any(type(v) is not int for v in values) or len(set(values))!=3:raise CatalogConfigError('ترتیب معنایی اولویت هنوز تأیید نشده است؛ کدها به ترتیب عددی مرتب نشدند.')
        primary='CASE '+''.join('WHEN [PriorityCode] = '+str(v)+' THEN '+str(i)+' ' for i,v in enumerate(values))+'ELSE 3 END ASC, '
    else:primary=''
    direction = 'ASC' if getattr(request, 'sort_by', '') in ('created_asc', 'oldest', 'asc') else 'DESC'
    return primary + '[' + policy['created_column'] + '] ' + direction + ', [' + policy['key_column'] + '] ' + direction

def answer_list(request,snapshot,settings,executor,rid,cancel_event=None,*,question=''):
    if (request.entity!='incident' or request.issue or request.operation!='list' or request.grouping
            or any(p.operator not in ('in','=') for p in request.predicates)):
        return None
    from app.sql_agent.semantic_request import contains,norm
    if any(contains(norm(question),w) for w in ('عنوان','شرح','توضیحات','شماره','تلفن','نام')):return None
    policy=policy_for(snapshot);spec=snapshot.sources['incident']
    fields=tuple(policy['list_fields'])
    if not fields or not set(fields)<=set(spec['columns']):raise CatalogConfigError('فیلدهای فهرست تأیید نشده‌اند.')
    # Explicit projection questions still use their existing path. A catalog
    # default must not substitute for the user's requested fields.
    service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
    _,source,_=service._mapping('incident');params=[];clauses=[]
    for p in request.predicates:
        if p.column not in spec['columns'] or not p.values:raise CatalogConfigError('قید مجاز نیست.')
        clauses.append('['+p.column+'] IN ('+','.join('?' for _ in p.values)+')');params.extend(p.values)
    limit=min(request.limit or 10,settings.sql_agent_max_rows)
    sql='SELECT TOP '+str(limit)+' '+', '.join('['+c+']' for c in fields)+' FROM '+source
    if clauses:sql+=' WHERE '+' AND '.join(clauses)
    sql+=' ORDER BY '+order_sql(request,policy)
    # Independent AST proof of the generated prepared statement, using bound
    # values only in a throwaway AST. The driver still receives placeholders.
    from sqlglot import parse_one,exp
    from app.sql_agent.semantic_request import validate_semantics
    values=iter(params)
    tree=parse_one(sql,read='tsql').transform(lambda n:exp.Literal.number(next(values)) if isinstance(n,exp.Placeholder) else n)
    validate_semantics(tree.sql(dialect='tsql'),request,snapshot)
    rows,meta=service._execute(sql,params,'incident',limit)
    # Post-execution validation
    for row in rows:
        for p in request.predicates:
            if p.column in row and p.operator in ('in', '=') and row[p.column] not in p.values:
                raise ValueError(f'RESULT_STATUS_MISMATCH: فیلتر وضعیت {p.column}={p.values} با رکورد تطابق ندارد.')
    if len(rows) > 1:
        created_col = policy.get('created_column', 'CreatedOn')
        if getattr(request, 'sort_by', '') in ('created_asc', 'oldest') and created_col in rows[0]:
            if str(rows[0][created_col]) > str(rows[-1][created_col]):
                raise ValueError('RESULT_ORDER_MISMATCH: جهت مرتب‌سازی صعودی با نتایج تطابق ندارد.')
        elif getattr(request, 'sort_by', '') in ('created_desc', 'newest') and created_col in rows[0]:
            if str(rows[0][created_col]) < str(rows[-1][created_col]):
                raise ValueError('RESULT_ORDER_MISMATCH: جهت مرتب‌سازی نزولی با نتایج تطابق ندارد.')

    is_single_record = (request.limit == 1 and (getattr(request, 'sort_by', '') in ('created_asc', 'oldest', 'created_desc', 'newest') or bool(request.order_column)))
    if request.limit == 1 and getattr(request, 'sort_by', '') in ('created_asc', 'oldest'):
        answer = 'قدیمی‌ترین تیکت منطبق در دامنهٔ مجاز، بر اساس تاریخ ایجاد و شناسهٔ پایدار.'
    elif request.limit == 1 and request.order_column:
        answer = 'آخرین تیکت منطبق در دامنهٔ مجاز، بر اساس تاریخ ایجاد و شناسهٔ پایدار.'
    elif getattr(request, 'sort_by', '') in ('created_asc', 'oldest'):
        answer = 'فهرست تیکت‌های منطبق از قدیمی‌ترین به جدیدترین.'
    elif request.sort_by:
        answer = 'تیکت‌های منطبق به ترتیب اولویت بالا، عادی و پایین؛ سپس تاریخ ایجاد و شناسه مرتب شده‌اند.'
    else:
        answer = 'فهرست محدود تیکت‌های منطبق با شرط‌های درخواست.'
    answer+=('\n'+str(len(rows))+' تیکت در این نتیجه نمایش داده شد؛ این تعداد، شمارش کل CRM نیست.' if rows else
             '\nپرس‌وجو موفق بود؛ تیکت منطبق پیدا نشد.')
    return dict(answer=answer,kind='prepared_sql',sources=[],provider='system',model='catalog',
        table=dict(columns=list(fields),rows=rows,**prepared_display(list(fields),rows,spec,{c:c for c in fields})),
        meta={**meta,'intent':'DATA','status':'done','answer_type':'single_record' if is_single_record else 'list','response_source':'prepared_sql',
            'entity':'incident','llm_calls':0,'data_reads':1,'request_id':rid,
            'catalog_version':snapshot.catalog_version,'semantic_version':snapshot.semantic_version,
            'context_projection':{c:c for c in fields},'sort_by':request.sort_by or 'created_desc'})

ORDINAL=re.compile(r'(?<!\w)(اولیش|دومیش|سومیش|اولی|دومی|سومی|اولین|دومین|سومین|اول|دوم|سوم)(?!\w)')

def restrict_list_display(result,snapshot):
    """Display selection does not widen readable columns; aliases need proof."""
    meta=result.meta or {};table=result.table or {}
    spec=snapshot.sources.get('incident',{})
    policy=spec.get('semantic_catalog')
    if not policy or meta.get('entity')!='incident' or meta.get('answer_type')!='list':return
    allowed=set(policy['list_fields']);projection=meta.get('context_projection') or {}
    columns=[c for c in table.get('columns',()) if projection.get(c,c) in allowed]
    table['columns']=columns
    table['rows']=[{c:r[c] for c in columns if c in r} for r in table.get('rows',())]
    for name in ('column_labels','value_labels'):
        if name in table:table[name]={k:v for k,v in table[name].items() if k in columns}

def ordinal(question):
    from app.core.text_normalization import normalize_text
    q=normalize_text(question);m=ORDINAL.search(q)
    if not m:return None
    # Ordinal CRM references never become a public request merely because
    # their detail grammar is unknown. Invalid remainder -> clarify locally.
    index=0 if m[1].startswith('اول') else 1 if m[1].startswith('دوم') else 2
    rest=q[:m.start()]+' '+q[m.end():]
    rest=re.sub(r'(?<!\w)(?:تیکت|ردیف|مورد|را|رو|چطور|شرح|جزئیات|توضیح|خلاصه|برایم|برام|لطفا|بده|بگو|نشان|نمایش|دوباره|کن|چیه|چیست|چی|هست|مربوط|درباره|درباره‌اش|دربارش|مشخصات|اطلاعات)(?!\w)',' ',rest)
    return index if not rest.strip(' ؟?!.،,') else -1

def result_reference(result,snapshot,turn,*,session_id=None,access_scope=None):
    meta=result.meta or {};table=result.table or {}
    if meta.get('status')!='done' or not meta.get('query_executed') or meta.get('entity') not in ('incident','opportunity','lead','quote','salesorder','invoice','account') or meta.get('answer_type')!='list':return None
    from app.services.incident_sql import normalize_canonical_guid
    spec=snapshot.sources[meta['entity']];idcol=spec['id_column'];projection=meta.get('context_projection') or {}
    identifiers=[]
    for row in table.get('rows',[]):
        values=[v for k,v in row.items() if k==idcol or projection.get(k)==idcol]
        if len(values)!=1 or not normalize_canonical_guid(values[0]):return None
        identifiers.append(normalize_canonical_guid(values[0]))
    if len(identifiers)!=len(set(identifiers)):return None
    result_id=secrets.token_hex(16);meta['result_id']=result_id;table['result_id']=result_id
    ref = dict(result_id=result_id,entity=meta['entity'],created=time.time(),turn=turn,
        semantic_version=snapshot.semantic_version or snapshot.catalog_version,
        row_ids=identifiers,sort_by=meta.get('sort_by','created_desc'),
        truncated=bool(meta.get('truncated')),displayed_count=len(identifiers))
    if session_id: ref['session_id']=session_id
    if access_scope: ref['access_scope']=access_scope
    return ref

def read_ordinal(reference,index,snapshot,settings,executor,rid,cancel_event=None,*,mode='detail',session_id=None):
    from app.services.incident_sql import normalize_canonical_guid
    from app.sql_agent.catalog import SqlAccessDenied
    if not reference:
        raise CatalogConfigError('مرجع فهرستی برای این ارجاع وجود ندارد؛ ابتدا فهرست موردنظر را درخواست کنید.')
    if session_id and reference.get('session_id') and reference.get('session_id') != session_id:
        raise SqlAccessDenied('دسترسی به مرجع این گفتگو مجاز نیست.')
    entity=(reference or {}).get('entity')
    if entity not in ('incident','opportunity','lead','quote','salesorder','invoice','account') or entity not in snapshot.sources:
        raise CatalogConfigError('مرجع فهرستی برای این ارجاع وجود ندارد؛ ابتدا فهرست موردنظر را درخواست کنید.')
    if reference.get('semantic_version')!=(snapshot.semantic_version or snapshot.catalog_version):
        raise CatalogConfigError('نسخه منابع از زمان ایجاد فهرست تغییر کرده است؛ فهرست را دوباره درخواست کنید.')
    policy=policy_for(snapshot) if entity=='incident' else {'result_ttl_seconds':900}
    ttl=policy.get('result_ttl_seconds', 900)
    if time.time()-reference.get('created',0)>ttl:
        raise CatalogConfigError('فهرست قبلی منقضی شده؛ دوباره فهرست را بخواهید.')
    count=len(reference.get('row_ids',()))
    if index<0 or index>=count:
        raise CatalogConfigError(f'شمارهٔ ردیف در فهرست نمایش‌داده‌شده وجود ندارد؛ شماره‌ای بین ۱ تا {count} انتخاب کنید یا فهرست را دوباره بخواهید.' if count>0 else 'فهرست نمایش‌داده‌شده خالی است؛ فهرست را دوباره درخواست کنید.')
    identifier=normalize_canonical_guid(reference['row_ids'][index])
    if not identifier:raise CatalogConfigError('مرجع ردیف معتبر نیست.')
    service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
    if entity in ('quote','salesorder','invoice') and mode not in ('note','owner'):
        from app.sql_agent.sales_documents import detail
        return detail(reference,index,snapshot,settings,executor,rid,cancel_event)
    if mode=='owner':
        from app.providers.base import ModelServiceError
        spec=snapshot.sources[entity];key=spec['id_column']
        if 'OwnerIdName' not in spec['columns']:raise ModelServiceError('OWNER_FIELD_UNAVAILABLE','ستون مجاز نام مالک این رکورد موجود نیست؛ رابطه یا مالک حدس زده نشد.',403)
        _,source,_=service._mapping(entity)
        fields=[key,'OwnerIdName']
        rows,meta=service._execute('SELECT TOP 2 '+', '.join('['+c+']' for c in fields)+' FROM '+source+' WHERE ['+key+'] = ? ORDER BY ['+key+']',[identifier],entity,2)
        if len(rows)!=1:raise CatalogConfigError('رکورد جاری دیگر یکتا یا در دسترس نیست.')
        owner=rows[0].get('OwnerIdName')
        return dict(answer='مالک ثبت‌شدهٔ همین ردیف: '+str(owner) if owner else 'نام نمایشی مالک برای این رکورد ثبت نشده است.',kind='prepared_sql',sources=[dict(type='current_authorized_record',table=spec['physical_name'])],provider='system',model='catalog',table=dict(columns=fields,rows=rows),
            meta={**meta,'status':'done','entity':entity,'answer_type':'detail','result_id':reference['result_id'],'request_id':rid,'response_source':'prepared_sql'})
    if mode=='note' or entity!='incident':
        spec=snapshot.sources[entity];key=spec['id_column']
        fields=[key] if mode=='note' else list(spec['columns'])
        _,source,_=service._mapping(entity)
        rows,meta=service._execute('SELECT TOP 2 '+', '.join('['+c+']' for c in fields)+' FROM '+source+' WHERE ['+key+'] = ? ORDER BY ['+key+']',[identifier],entity,2)
        if len(rows)!=1 or str(rows[0].get(key,'')).lower()!=identifier.lower():
            raise CatalogConfigError('رکورد جاری دیگر یکتا یا در دسترس نیست.')
        if mode=='note':
            from app.sql_agent.record_notes import read_current_note
            data=read_current_note(service,identifier,entity);data['meta']['request_id']=rid
            return data
        return dict(answer='اطلاعات ثبت‌شدهٔ همان ردیف.',kind='prepared_sql',sources=[],provider='system',model='catalog',table=dict(columns=fields,rows=rows),
            meta={**meta,'status':'done','entity':entity,'answer_type':'detail','result_id':reference['result_id'],'request_id':rid,'response_source':'prepared_sql'})
    fields=[c for c in policy['detail_fields'] if c in snapshot.sources['incident']['columns']]
    if not fields:raise CatalogConfigError('فیلد جزئیات تأیید نشده است.')
    rows,meta=service.incident_record(identifier,fields,detect_duplicate=True)
    if len(rows)>1:raise CatalogConfigError('مرجع رکورد یکتا نیست.')
    spec=snapshot.sources['incident'];columns=list(rows[0]) if rows else fields
    answer=('اطلاعات ثبت‌شدهٔ ردیف '+str(index+1)+' از همان فهرست قبلی.' if rows else
        'این رکورد دیگر در دسترس خواندن نیست یا حذف شده است؛ نتیجهٔ قبلی از cache بازگردانده نشد.')
    if rows:
        row=rows[0]
        description=row.get('Description')
        if mode=='advice':
            answer=('اطلاعات ثبت‌شدهٔ همین تیکت (استخراج محلی):\n'+
                (description if isinstance(description,str) and description.strip() else 'شرحی ثبت نشده است؛ فیلدهای مجاز در جدول آمده‌اند.')+
                '\n\nراهنمای عمومی، نه تحلیل اختصاصی این تیکت:\n'
                'برای همین تیکتِ انتخاب‌شده، شرح و اقدامات ثبت‌شده را بررسی کنید؛ مشکل را بازتولید کنید، '
                'اقدام مجاز و نتیجه را ثبت کنید و در صورت نیاز به مسئول مربوط ارجاع دهید. '
                'این راهنمای عمومی است؛ علت یا راه‌حل اختصاصی از داده موجود احراز نشده است.\n'
                'پاسخ پیشنهادی: «درخواست شما در حال بررسی است. لطفاً مراحل بروز مشکل و پیام خطا را '
                'از مسیر مجاز ارسال کنید؛ پس از بررسی نتیجه را اطلاع می‌دهیم.»')
        elif mode=='summary' and isinstance(description,str) and description.strip():
            sentences=re.split(r'(?<=[.!؟])\s+|\n+',description.strip())
            selected=[];size=0
            for sentence in sentences:
                if selected and (len(selected)>=3 or size+len(sentence)>1000):break
                selected.append(sentence);size+=len(sentence)
            excerpt='\n'.join(selected)
            if len(excerpt)>1500:excerpt=excerpt[:1500].rsplit(' ',1)[0]+'…'
            answer='خلاصهٔ استخراجی از متن ثبت‌شده؛ بدون تحلیل علت:\n'+excerpt
        elif mode=='summary':answer='خلاصهٔ رکورد: شرحی ثبت نشده است؛ اطلاعات تأییدشده در جدول آمده است.'
        elif isinstance(description,str) and description.strip():answer+='\nشرح ثبت‌شده:\n'+description
    return dict(answer=answer,
        kind='prepared_sql',sources=[],provider='system',model='catalog',
        table=dict(columns=columns,rows=rows,**prepared_display(columns,rows,spec,{c:c for c in columns})),
        meta={**meta,'status':'done','intent':'DATA','entity':'incident','answer_type':'detail',
            'request_id':rid,'llm_calls':0,'data_reads':1,'response_source':'prepared_sql',
            'semantic_version':snapshot.semantic_version,'result_id':reference['result_id']})
