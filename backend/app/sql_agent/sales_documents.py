"""Typed, parameterized owner sales reads. No generated SQL or currency conversion."""
from datetime import datetime
import time
from app.sql_agent.catalog import CatalogConfigError, require_pilot_data_access
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display

HEADERS={'quote':('پیش‌فاکتور','quotedetail','QuoteId'),
         'salesorder':('سفارش فروش','salesorderdetail','SalesOrderId'),
         'invoice':('فاکتور','invoicedetail','InvoiceId')}
ALL_HEADERS={**HEADERS,'contract':('قرارداد','contractdetail','ContractId')}

def reference_id(reference,index,snapshot):
    from app.services.incident_sql import normalize_canonical_guid
    require_pilot_data_access(snapshot)
    if (not reference or reference.get('entity') not in snapshot.sources or type(index) is not int
        or not 0<=index<len(reference.get('row_ids',())) or time.time()-reference.get('created',0)>900
        or reference.get('semantic_version')!=(snapshot.semantic_version or snapshot.catalog_version)):
        raise CatalogConfigError('مرجع منقضی یا نامعتبر است؛ داده قبلی جای مجوز تازه نیست.')
    identifier=normalize_canonical_guid(reference['row_ids'][index])
    if not identifier:raise CatalogConfigError('شناسه مرجع معتبر نیست.')
    return identifier

def service_for(snapshot,settings,executor,rid,cancel_event):
    require_pilot_data_access(snapshot)
    return CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)

def read(service,entity,fields,where='',params=(),limit=20,order=None):
    spec=service._snapshot.sources[entity]
    if not set(fields)<=set(spec['columns']):raise CatalogConfigError('ستون خواندن فروش مجاز نیست.')
    _,source,_=service._mapping(entity)
    sql='SELECT TOP '+str(limit)+' '+','.join('['+c+']' for c in fields)+' FROM '+source
    if where:sql+=' WHERE '+where
    sql+=' ORDER BY '+(order or '['+spec['id_column']+'] DESC')
    rows,meta=service._execute(sql,list(params),entity,limit)
    return rows,{**meta,'limit_reached':len(rows)>=limit}

def table_for(rows,fields,spec,meta=None):
    return dict(columns=fields,rows=rows,**prepared_display(fields,rows,spec,{c:c for c in fields}),
                **({'truncated':bool(meta.get('truncated')),'limit_reached':bool(meta.get('limit_reached'))} if meta else {}))

def labels(service,entity,ids,fields):
    ids=list(dict.fromkeys(str(x) for x in ids if x))[:20]
    if not ids:return []
    key=service._snapshot.sources[entity]['id_column']
    return read(service,entity,fields,'['+key+'] IN ('+','.join('?' for _ in ids)+')',ids)[0]

def envelope(service,entity,rows,fields,meta,answer,kind='list',related=None,result_id=None):
    spec=service._snapshot.sources[entity]
    warnings=[]
    if meta.get('limit_reached'):warnings.append('خروجی به سقف رسید؛ کامل‌بودن فهرست احراز نشده است.')
    for col,opt in spec.get('option_values',{}).items():
        if opt.get('status')=='conflicting_metadata':
            warnings.append('برچسب '+col+' در metadata زبان '+str(opt.get('language_id'))+' متعارض است؛ کد خام نمایش داده می‌شود.')
    answer+='\n'+'\n'.join(warnings) if warnings else ''
    tbl = table_for(rows,fields,spec,meta) if rows else None
    res_id = result_id if rows else None
    return dict(answer=answer,kind='prepared_sql',sources=[dict(table=spec['physical_name'],type='authorized_sql')],provider='system',model='catalog',
        table=tbl,meta={**meta,'status':'done','intent':'DATA','entity':entity,'answer_type':kind,
        'response_source':'prepared_sql','request_id':service._request_id,'context_projection':{c:c for c in fields},
        'sort_by':'created_desc','related_tables':related or [],'result_id':res_id,'warnings':warnings})

def detail(reference,index,snapshot,settings,executor,rid,cancel_event=None):
    identifier=reference_id(reference,index,snapshot);entity=reference['entity'];spec=snapshot.sources[entity]
    service=service_for(snapshot,settings,executor,rid,cancel_event)
    fields=list(spec['columns']);rows,meta=read(service,entity,fields,'['+spec['id_column']+'] = ?',[identifier],2)
    if len(rows)!=1:raise CatalogConfigError('رکورد جاری دیگر یکتا یا قابل خواندن نیست.')
    related=[];answer='اطلاعات ثبت‌شدهٔ همان '+ALL_HEADERS[entity][0]+' و اقلام مرتبط با شناسهٔ آن.'
    child,fk=ALL_HEADERS[entity][1:];child_spec=snapshot.sources[child]
    child_fields=list(child_spec['columns'])
    items,imeta=read(service,child,child_fields,'['+fk+'] = ?',[identifier],20,
        '[LineItemNumber],['+child_spec['id_column']+']' if 'LineItemNumber' in child_fields else None)
    related.append(dict(title='اقلام همین سند؛ حداکثر ۲۰ ردیف',entity=child,**table_for(items,child_fields,child_spec,imeta)))
    currencies=labels(service,'transactioncurrency',[rows[0].get('TransactionCurrencyId'),*[r.get('TransactionCurrencyId') for r in items]],
        ['TransactionCurrencyId','ISOCurrencyCode','CurrencyName','CurrencyPrecision'])
    if currencies:related.append(dict(title='ارز ثبت‌شده؛ بدون تبدیل',entity='transactioncurrency',columns=list(currencies[0]),rows=currencies))
    money=rows[0].get('TotalAmount');currency=next((r.get('ISOCurrencyCode') or r.get('CurrencyName') for r in currencies if str(r['TransactionCurrencyId'])==str(rows[0].get('TransactionCurrencyId'))),'ارز نامشخص')
    number=rows[0].get({'quote':'QuoteNumber','salesorder':'OrderNumber','invoice':'InvoiceNumber','contract':'ContractNumber'}.get(entity,'Name')) or rows[0].get('Name') or 'بدون شماره نمایشی'
    answer=ALL_HEADERS[entity][0]+' '+str(number)+'؛ مبلغ ثبت‌شده '+str(money)+' '+str(currency)+'؛ '+str(len(items))+' قلم در خروجی'+(' محدودشده.' if imeta.get('truncated') else '.')
    products=labels(service,'product',[r.get('ProductId') for r in items],['ProductId','Name','ProductNumber'])
    if products:related.append(dict(title='محصولات اقلام همین سند',entity='product',columns=list(products[0]),rows=products))
    answer+='\nمبلغ سند: TotalAmount؛ مالیات TotalTax، تخفیف TotalDiscountAmount و حمل FreightAmount جدا نمایش داده شده‌اند. اقلام به مبلغ هدر دوباره افزوده نشده‌اند.'
    if imeta.get('truncated') or imeta.get('limit_reached'):answer+='\nخروجی اقلام به سقف رسید؛ کامل‌بودن اقلام این سند احراز نشده است.'
    if any(r.get('UoMId') for r in items):answer+='\nشناسهٔ واحد ثبت‌شده نمایش داده می‌شود؛ نام واحد در دامنهٔ خواندن مجاز موجود نیست.'
    return envelope(service,entity,rows,fields,meta,answer,'detail',related,reference['result_id'])

def resolve_name(service,p):
    target='account' if p['role']=='customer' else 'systemuser' if p['role']=='owner' else None
    if not target:return None
    spec=service._snapshot.sources[target];column='Name' if target=='account' else 'FullName';key=spec['id_column']
    rows,_=read(service,target,[key,column],'['+column+'] = ?',[p['name']],2)
    if len(rows)==1:return rows[0][key]
    if len(rows)>1:return None
    import re
    norm_name = str(p['name'] or '').translate(str.maketrans('يىك', 'ییک')).replace('‌', ' ').strip()
    if norm_name != p['name']:
        rows,_=read(service,target,[key,column],'['+column+'] = ?',[norm_name],2)
        if len(rows)==1:return rows[0][key]
        if len(rows)>1:return None
    stripped_prefix = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
    if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] = ?',[stripped_prefix],2)
        if len(rows)==1:return rows[0][key]
        if len(rows)>1:return None
    if len(norm_name) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] LIKE ?',[f'%{norm_name}%'],2)
        if len(rows)==1:return rows[0][key]
    if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] LIKE ?',[f'%{stripped_prefix}%'],2)
        if len(rows)==1:return rows[0][key]
    return None

def related(reference,index,target,snapshot,settings,executor,rid,cancel_event=None,all_documents=False):
    identifier=reference_id(reference,index,snapshot);origin=reference['entity']
    service=service_for(snapshot,settings,executor,rid,cancel_event);spec=snapshot.sources[origin]
    fields=[spec['id_column']]+(['QualifyingOpportunityId'] if origin=='lead' else [])
    anchor,ameta=read(service,origin,fields,'['+spec['id_column']+'] = ?',[identifier],2)
    if len(anchor)!=1:raise CatalogConfigError('مرجع رابطه دیگر قابل خواندن نیست.')
    if origin=='lead':
        edge=next((r for r in snapshot.relationships if r['name']=='lead_qualifying_opportunity'),None)
        if not edge:raise CatalogConfigError('رابطه سرنخ به فرصت مجاز نیست.')
        opportunity=anchor[0].get('QualifyingOpportunityId')
        if not opportunity:
            return envelope(service,origin,anchor,fields,ameta,'QualifyingOpportunityId این سرنخ تهی است؛ مسیر معکوس OriginatingLeadId مجاز نیست و نبود همه فرصت‌ها یا اسناد اثبات نشده است.','detail',result_id=reference['result_id'])
        origin='opportunity';identifier=opportunity
        if target=='opportunity' and not all_documents:
            s=snapshot.sources[target];fs=list(s['columns'])
            rows,meta=read(service,target,fs,'[OpportunityId] = ?',[identifier],2)
            return envelope(service,target,rows,fs,meta,'فرصت متصل از QualifyingOpportunityId همین سرنخ؛ این خواندن همه مسیرهای معکوس را اثبات نمی‌کند.')
    if all_documents:
        if origin!='opportunity':raise CatalogConfigError('فهرست همه اسناد فقط از فرصت یا سرنخ مرتبط پشتیبانی می‌شود.')
        # Traverse the approved forward sales chain, preserving direct and indirect paths.
        collected={};tables=[];truncated=False
        for entity in ('quote','salesorder','invoice'):
            s=snapshot.sources[entity];conditions=['[OpportunityId] = ?'];params=[identifier]
            if not any(r['from']==entity and r['to']=='opportunity' and r['from_column']=='OpportunityId' for r in snapshot.relationships):
                raise CatalogConfigError('رابطه مستقیم سند به فرصت مجاز نیست.')
            parent,fk=('quote','QuoteId') if entity=='salesorder' else ('salesorder','SalesOrderId') if entity=='invoice' else (None,None)
            if parent and collected.get(parent):
                if not any(r['from']==entity and r['to']==parent and r['from_column']==fk for r in snapshot.relationships):
                    raise CatalogConfigError('رابطه زنجیره اسناد مجاز نیست.')
                ids=[r[snapshot.sources[parent]['id_column']] for r in collected[parent]]
                conditions.append('['+fk+'] IN ('+','.join('?' for _ in ids)+')');params.extend(ids)
            fs=[c for c in [s['id_column'],'Name','CreatedOn','OpportunityId','QuoteId','SalesOrderId','TotalAmount','TransactionCurrencyId'] if c in s['columns']]
            rows,meta=read(service,entity,fs,' OR '.join(conditions),params,20,'[CreatedOn] DESC,['+s['id_column']+'] DESC')
            collected[entity]=rows;truncated=truncated or meta.get('truncated',False) or meta.get('limit_reached',False)
            tables.append(dict(title=HEADERS[entity][0]+' مرتبط',entity=entity,**table_for(rows,fs,s,meta)))
        answer='اسناد مرتبط از lookup مستقیم فرصت و زنجیرهٔ پیش‌فاکتور ← سفارش ← فاکتور خوانده شدند؛ شباهت نام مشتری استفاده نشده است.'
        if truncated:answer+='\nحداقل یک فهرست به سقف رسید؛ کامل‌بودن زنجیره و مسیرهای والدهای خارج از خروجی احراز نشده است.'
        return envelope(service,reference['entity'],anchor,fields,ameta,answer,'detail',tables,reference['result_id'])
    edge=next((r for r in snapshot.relationships if (r['from'],r['to']) in ((target,origin),(origin,target))),None)
    if not edge:raise CatalogConfigError('رابطه مستقیم درخواست‌شده در scope تأیید نشده است.')
    s=snapshot.sources[target];fs=list(s['columns']) if target in ('opportunity','opportunityproduct') else [c for c in [s['id_column'],'Name','CreatedOn','TotalAmount','TransactionCurrencyId'] if c in s['columns']]
    if edge['from']==target:where='['+edge['from_column']+'] = ?';params=[identifier]
    else:
        source_spec=snapshot.sources[origin]
        values,_=read(service,origin,[source_spec['id_column'],edge['from_column']],'['+source_spec['id_column']+'] = ?',[identifier],2)
        if len(values)!=1:raise CatalogConfigError('مرجع رابطه معتبر نیست.')
        where='['+edge['to_column']+'] = ?';params=[values[0].get(edge['from_column'])]
    rows,meta=read(service,target,fs,where,params,20,'[CreatedOn] DESC,['+s['id_column']+'] DESC')
    return envelope(service,target,rows,fs,meta,'رکوردهای مرتبط فقط از رابطهٔ '+edge['name']+'؛ حداکثر ۲۰ ردیف.')

def answer(p,snapshot,settings,executor,rid,cancel_event=None,reference=None,index=None,*,date_bounds=()):
    entity=p['entity'];service=service_for(snapshot,settings,executor,rid,cancel_event)
    company_name = None

    def account_match():
        match, details = service._lookup_account_name(p['name'])
        if match:
            return match, None
        options = [item['name'] for item in details.get('candidates', [])]
        answer = ('کدام شرکت را در نظر دارید؟ ' + '، '.join(options) if options
                  else 'لطفاً نام کامل شرکت موردنظر را مشخص کنید.')
        result = limitation(rid, entity, answer)
        result['meta'].update(reason=details['resolution'], clarification_options=options)
        return None, result

    if entity == 'lead' and (p.get('requested_field') in ('unpursued', 'unfollowed') or p.get('mode') == 'unpursued' or p.get('operation') == 'unpursued_leads'):
        sql = (
            'SELECT COUNT_BIG([LeadId]) AS [total_count] FROM dbo.LeadBase L '
            'WHERE L.[StateCode] = 0 '
            'AND NOT EXISTS (SELECT 1 FROM dbo.ActivityPointerBase A WHERE A.[RegardingObjectId] = L.[LeadId] AND A.[RegardingObjectTypeCode] = 4) '
            'AND NOT EXISTS (SELECT 1 FROM dbo.AnnotationBase N WHERE N.[ObjectId] = L.[LeadId] AND N.[ObjectTypeCode] = 4)'
        )
        rows, meta = service._execute(sql, [], 'lead', 1)
        cnt = rows[0].get('total_count', 0)
        return envelope(service, 'lead', rows, ['total_count'], meta, f'تعداد سرنخ‌های باز بدون هیچ‌گونه فعالیت یا یادداشت پیگیری: {cnt} سرنخ.', 'count'), None
    if entity == 'incident' and (p.get('requested_field') in ('subject_rank', 'frequent_subjects') or p.get('operation') == 'subject_ticket_rank'):
        where = ['[SubjectIdName] IS NOT NULL']
        params = []
        if p.get('date_period', 'none') != 'none':
            from app.sql_agent.temporal_contract import calculate_temporal_bounds
            bounds = calculate_temporal_bounds(p['date_period'])
            where += ['[CreatedOn] >= ?', '[CreatedOn] < ?']
            params += [bounds.start_utc, bounds.end_utc]
        sql = (
            f'SELECT TOP 5 [SubjectIdName], COUNT_BIG([IncidentId]) AS [ticket_count] FROM dbo.Incident '
            f'WHERE {" AND ".join(where)} '
            f'GROUP BY [SubjectIdName] ORDER BY COUNT_BIG([IncidentId]) DESC'
        )
        rows, meta = service._execute(sql, params, 'incident', 5)
        text_lines = [f"{i+1}. {r['SubjectIdName']}: {r['ticket_count']} تیکت" for i, r in enumerate(rows)]
        summary = "سوژه‌های پرتکرار تیکت‌ها در این دوره:\n" + "\n".join(text_lines) if rows else "تیکتی با سوژه ثبت‌شده در این بازه یافت نشد."
        return envelope(service, 'incident', rows, ['SubjectIdName', 'ticket_count'], meta, summary, 'aggregate'), None
    if p['operation'] in ('customer_ticket_rank','max_company_invoice'):
        return customer_extreme(p,service),None
    if p['requested_field'] in ('notes','emails','calls','responses'):
        if p['requested_field'] == 'responses':
            return check_ticket_responses(service, reference, index), None
        return bound_record_text(p,reference,index,service),None
    if p['requested_field'] in ('related','sales_documents'):
        return related(reference,index,entity,snapshot,settings,executor,rid,cancel_event,p['requested_field']=='sales_documents'),None
    if entity=='account' and p['name'] and p['role']=='customer' and p['requested_field'] in ('default','description'):
        if settings.text2sql_enabled:
            match, clarification = account_match()
            if clarification:
                return clarification, None
            identifier, company_name = match
        else:
            identifier=resolve_name(service,p)
        if identifier is None:return limitation(rid,entity,'مشتری یکتای مجاز پیدا نشد؛ نام دقیق یا شناسه لازم است.'),None
        spec=snapshot.sources[entity];fields=list(spec['columns']);rows,meta=read(service,entity,fields,'[AccountId] = ?',[identifier],2)
        summary = (f'برای {company_name}: اطلاعات ثبت‌شدهٔ حساب.' if company_name
                   else 'اطلاعات ثبت‌شدهٔ همان مشتری حقوقی، با تطبیق دقیق نام.')
        return envelope(service,entity,rows,fields,meta,summary,'list'),None
    if entity in ('product','transactioncurrency','systemuser','contact'):
        if p['name'] or p['status']!='preserve' or p['priority']!='preserve' or p.get('date_start') or p['date_period']!='none':
            return limitation(rid,entity,'این ترکیب فیلتر در ابزار مرجع فعلی پشتیبانی نمی‌شود؛ شرطی حذف نشد.','unsupported'),None
        spec=snapshot.sources[entity]
        if p['operation']=='count':
            _,source,_=service._mapping(entity)
            rows,meta=service._execute('SELECT COUNT_BIG(['+spec['id_column']+']) AS [total_count] FROM '+source,[],entity,1)
            return envelope(service,entity,rows,['total_count'],meta,'تعداد دقیق: '+str(rows[0]['total_count']),'count'),None
        if p['operation']!='list':return limitation(rid,entity,'عملیات این منبع پشتیبانی نشده است.','unsupported'),None
        fields=[c for c in (spec['id_column'],'Name','FullName','ProductNumber','ISOCurrencyCode','CurrencyName','CreatedOn','StateCode') if c in spec['columns']]
        rows,meta=read(service,entity,fields,limit=min(p['limit'] or 10,20))
        return envelope(service,entity,rows,fields,meta,'فهرست مرجع در سقف خروجی؛ شناسه‌ها در جزئیات فنی نمایش داده می‌شوند.'),None
    if entity == 'contract':
        if entity not in snapshot.sources:return limitation(rid,entity,'دسترسی خواندن به موجودیت «قرارداد» (ContractBase) برای کاربر Reader هنوز فعال نشده است.','unsupported'),None
    elif entity not in HEADERS:return None,None
    spec=snapshot.sources[entity];where=[];params=[]
    if p['name']:
        if p['role'] not in ('customer','owner'):return limitation(rid,entity,'نقش نام باید مشتری یا مالک باشد.'),None
        if p['role']=='customer' and settings.text2sql_enabled:
            match, clarification = account_match()
            if clarification:
                return clarification, None
            identifier, company_name = match
        else:
            identifier=resolve_name(service,p)
        if identifier is None:
            name_val = p.get('name') or ''
            role_lbl = 'مشتری' if p.get('role') == 'customer' else 'مالک'
            return limitation(rid, entity, f'{role_lbl} با نام {name_val} پیدا نشد.' if name_val else f'{role_lbl} پیدا نشد.', status='done'), None
        col='CustomerId' if p['role']=='customer' else 'OwnerId';type_col=col+'Type'
        code=snapshot.entity_codes.get('account' if p['role']=='customer' else 'systemuser')
        if type(code) is not int or type_col not in spec['columns']:return limitation(rid,entity,'نوع lookup این نقش احراز نشده است؛ فیلتر حدس زده نشد.','unsupported'),None
        where+=['['+col+'] = ?','['+type_col+'] = ?'];params.extend([identifier,code])
    if p['status']!='preserve':
        if ':' not in p['status']:return limitation(rid,entity,'معنای وضعیت این سند تأیید نشده است.','unsupported'),None
        col,values=p['status'].split(':');numbers=[int(v) for v in values.split(',')]
        allowed={v['value'] for v in spec.get('option_values',{}).get(col,{}).get('values',())}
        if col not in ('StateCode','StatusCode') or not set(numbers)<=allowed:raise CatalogConfigError('وضعیت این موجودیت معتبر نیست.')
        where.append('['+col+'] IN ('+','.join('?' for _ in numbers)+')');params.extend(numbers)
    if date_bounds:
        if 'CreatedOn' not in spec['columns']:
            return limitation(rid,entity,'فعلاً پشتیبانی نمی‌شود. تاریخ ایجاد در محدودهٔ مجاز نیست.','unsupported'),None
        where+=['[CreatedOn] >= ?','[CreatedOn] < ?'];params.extend(date_bounds)
    elif p.get('date_start'):
        where+=['[CreatedOn] >= ?','[CreatedOn] < ?'];params.extend([datetime.fromisoformat(p['date_start']),datetime.fromisoformat(p['date_end'])])
    elif p.get('date_period','none')!='none':
        if p['date_period'] not in ('today','yesterday','this_week','last_week','this_month','last_month','this_year','recent_days'):
            return limitation(rid,entity,'بازه زمانی پشتیبانی نشده است.','unsupported'),None
        from app.sql_agent.temporal_contract import calculate_temporal_bounds
        bounds=calculate_temporal_bounds(p['date_period'])
        where+=['[CreatedOn] >= ?','[CreatedOn] < ?'];params.extend([bounds.start_utc,bounds.end_utc])
    if p['priority']!='preserve':return limitation(rid,entity,'فیلتر اولویت این سند پشتیبانی نشده است.','unsupported'),None
    _,source,_=service._mapping(entity);predicate=' WHERE '+' AND '.join(where) if where else ''
    operation=p['operation'];limit=min(p['limit'] or 10,20)
    if operation=='count':
        rows,meta=service._execute('SELECT COUNT_BIG(['+spec['id_column']+']) AS [total_count] FROM '+source+predicate,params,entity,1)
        if len(rows)!=1 or type(rows[0].get('total_count')) is not int:raise CatalogConfigError('نتیجه شمارش معتبر نیست.')
        data=envelope(service,entity,rows,['total_count'],meta,'تعداد دقیق '+ALL_HEADERS[entity][0]+' منطبق: '+str(rows[0]['total_count']),'count')
    elif operation=='sum':
        rows,meta=service._execute('SELECT [TransactionCurrencyId],SUM([TotalAmount]) AS [total_amount],COUNT_BIG(['+spec['id_column']+']) AS [document_count] FROM '+source+predicate+' GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]',params,entity,20)
        meta['limit_reached']=len(rows)>=20
        currency_fields = ['TransactionCurrencyId','ISOCurrencyCode','CurrencyName','CurrencyPrecision']
        currencies=(labels(service,'transactioncurrency',[r.get('TransactionCurrencyId') for r in rows],currency_fields)
                    if not getattr(settings, 'unified_chat_enabled', False) or set(currency_fields) <= set(
                        snapshot.sources.get('transactioncurrency', {}).get('columns', ())) else [])
        extra=[dict(title='ارزهای ثبت‌شده',entity='transactioncurrency',columns=list(currencies[0]),rows=currencies)] if currencies else []
        names={str(r['TransactionCurrencyId']):r.get('ISOCurrencyCode') or r.get('CurrencyName') for r in currencies}
        summary='؛ '.join(str(r['total_amount'])+' '+str(names.get(str(r.get('TransactionCurrencyId')),'ارز نامشخص'))+' برای '+str(r['document_count'])+' سند' for r in rows) or 'سند منطبق وجود ندارد.'
        data=envelope(service,entity,rows,['TransactionCurrencyId','total_amount','document_count'],meta,summary+'\nجمع TotalAmount در سطح هدر و جدا برای هر TransactionCurrencyId؛ بدون join اقلام و بدون تبدیل ارز. مالیات، تخفیف و حمل دوباره به این مبلغ افزوده نشده‌اند.','aggregate',extra)
    elif operation=='list':
        fields=[c for c in [spec['id_column'],'Name',{'quote':'QuoteNumber','salesorder':'OrderNumber','invoice':'InvoiceNumber','contract':'ContractNumber'}.get(entity,'Name'),'CreatedOn','StateCode','StatusCode','CustomerId','OwnerId','TotalAmount','TransactionCurrencyId'] if c in spec['columns']]
        rows,meta=read(service,entity,fields,' AND '.join(where),params,limit,'[CreatedOn] DESC,['+spec['id_column']+'] DESC')
        if not rows:
            doc_lbl = ALL_HEADERS.get(entity, (entity,))[0]
            cust_name = company_name or p.get('name') or ''
            if cust_name:
                ans = f'برای {cust_name} {doc_lbl}ی ثبت نشده.'
            else:
                ans = f'هیچ {doc_lbl}ی با این شرایط در سیستم ثبت نشده.'
            return envelope(service, entity, [], fields, meta, ans), None
        data=envelope(service,entity,rows,fields,meta,'فهرست '+ALL_HEADERS[entity][0]+' منطبق؛ حداکثر '+str(limit)+' رکورد، با ترتیب زمان ایجاد و شناسه.')
    else:return limitation(rid,entity,'عملیات این سند پشتیبانی نشده است.','unsupported'),None
    if company_name:data['answer']=f"برای {company_name}: {data['answer']}"
    if p.get('date_start'):data['answer']+='\nبازه روی زمان خام CreatedOn است: شروع شامل و پایان خارج؛ تبدیل timezone اعمال نشده است.'
    scope=dict(entity=entity,operation=operation,document_request=dict(p),created_at=time.time(),
               catalog_version=snapshot.catalog_version,semantic_version=snapshot.semantic_version,limit=limit)
    return data,scope

def limitation(rid,entity,text,status='clarify'):
    return dict(answer=text,kind='clarification',sources=[],provider='system',model='catalog',meta=dict(status=status,reason='sales_contract_unavailable',entity=entity,query_executed=False,request_id=rid))

def customer_extreme(p,service):
    """One physical source, exact rank; all ties within the visible cap, typed lookups."""
    snapshot=service._snapshot;entity=p['entity'];rid=service._request_id;spec=snapshot.sources[entity]
    date_filter=''
    date_params=[]
    if p.get('date_period','none')!='none':
        if p['date_period'] not in ('today','yesterday','this_week','last_week','this_month','last_month','this_year','recent_days'):
            return limitation(rid,entity,'بازه زمانی پشتیبانی نشده است.','unsupported')
        from app.sql_agent.temporal_contract import calculate_temporal_bounds
        bounds=calculate_temporal_bounds(p['date_period'])
        date_filter=' AND [CreatedOn] >= ? AND [CreatedOn] < ?'
        date_params=[bounds.start_utc,bounds.end_utc]
    if p['name'] or p['status']!='preserve' or p['priority']!='preserve' or p.get('date_start'):
        return limitation(rid,entity,'این شاخص فعلاً برای کل دامنهٔ مجاز و بدون فیلتر اضافی پشتیبانی می‌شود؛ شرط سؤال حذف نشد.','unsupported')
    account=snapshot.entity_codes.get('account');contact=snapshot.entity_codes.get('contact')
    if type(account) is not int or type(contact) is not int:
        return limitation(rid,entity,'نوع مشتری حقوقی/حقیقی در metadata احراز نشده است.','unsupported')
    _,source,_=service._mapping(entity);params=[]
    if p['operation']=='customer_ticket_rank' and entity=='incident':
        fields=['CustomerId','CustomerIdType','ticket_count']
        sql=('WITH grouped AS (SELECT [CustomerId],[CustomerIdType],COUNT_BIG([IncidentId]) AS [ticket_count] FROM '+source+
             ' WHERE [CustomerId] IS NOT NULL AND [CustomerIdType] IN (?,?)'+date_filter+' GROUP BY [CustomerId],[CustomerIdType]),'
             ' ranked AS (SELECT [CustomerId],[CustomerIdType],[ticket_count],DENSE_RANK() OVER (ORDER BY [ticket_count] DESC) AS [metric_rank] FROM grouped)'
             ' SELECT TOP 20 [CustomerId],[CustomerIdType],[ticket_count] FROM ranked WHERE [metric_rank]=1 ORDER BY [CustomerIdType],[CustomerId]')
        params=[account,contact]+date_params
        explanation='بیشترین تعداد دقیق تیکت برای مشتری حقوقی یا حقیقی، با تفکیک نوع مشتری؛ همهٔ رتبه‌های مساوی تا سقف ۲۰ ردیف. تیکت فاقد مشتری یا نوع مشتری تأییدشده از این رتبه‌بندی خارج است.'
    elif p['operation']=='max_company_invoice' and entity=='invoice':
        fields=['InvoiceId','CustomerId','CustomerIdType','TransactionCurrencyId','TotalAmount']
        sql=('WITH ranked AS (SELECT '+','.join('['+c+']' for c in fields)+
             ',DENSE_RANK() OVER (PARTITION BY [TransactionCurrencyId] ORDER BY [TotalAmount] DESC) AS [metric_rank] FROM '+source+
             ' WHERE [TotalAmount] IS NOT NULL AND [TransactionCurrencyId] IS NOT NULL AND [CustomerId] IS NOT NULL AND [CustomerIdType]=?'+date_filter+')'
             ' SELECT TOP 20 '+','.join('['+c+']' for c in fields)+' FROM ranked WHERE [metric_rank]=1 ORDER BY [TransactionCurrencyId],[InvoiceId]')
        params=[account]+date_params
        explanation='بیشترین TotalAmount در سطح هدر فاکتورِ مشتری حقوقی، جدا برای هر ارز؛ رتبه‌های مساوی تا سقف ۲۰ ردیف. مشتری حقیقی و مبلغ/ارز/مشتری تهی خارج‌اند. ارزهای متفاوت مقایسه یا تبدیل نشده‌اند؛ اقلام join نشده و مالیات/تخفیف دوباره جمع نشده‌اند.'
    else:return limitation(rid,entity,'شاخص با موجودیت درخواست‌شده سازگار نیست.','unsupported')
    rows,meta=service._execute(sql,params,entity,20);meta['limit_reached']=len(rows)>=20
    for target,code,namecol in [('account',account,'Name'),('contact',contact,'FullName')]:
        wanted=[r['CustomerId'] for r in rows if r['CustomerIdType']==code]
        if wanted and target in snapshot.sources:
            found=labels(service,target,wanted,[snapshot.sources[target]['id_column'],namecol])
            names={str(r[snapshot.sources[target]['id_column']]).lower():r.get(namecol) for r in found}
            for row in rows:
                if row['CustomerIdType']==code:row['CustomerName']=names.get(str(row['CustomerId']).lower())
    fields=fields+['CustomerName']
    if entity=='invoice':
        currency=labels(service,'transactioncurrency',[r['TransactionCurrencyId'] for r in rows],['TransactionCurrencyId','ISOCurrencyCode','CurrencyName'])
        names={str(r['TransactionCurrencyId']).lower():r.get('ISOCurrencyCode') or r.get('CurrencyName') for r in currency}
        for row in rows:row['CurrencyName']=names.get(str(row['TransactionCurrencyId']).lower())
        fields+=['CurrencyName']
    if not rows:
        target_title = 'فاکتوری' if entity == 'invoice' else 'سفارشی' if entity == 'salesorder' else 'تیکتی'
        customer_type_desc = 'مشتریان حقوقی' if entity == 'invoice' else 'مشتریان'
        period_str = p.get('date_period', '')
        if period_str in ('this_year', 'year', 'امسال', 'سال جاری'):
            ans_text = f'برای {customer_type_desc}، {target_title} در سال جاری (تا امروز) در دامنهٔ مجاز یافت نشد.'
            if entity == 'invoice':
                ans_text += '\nمی‌توانید بپرسید: «بیشترین فاکتور بدون بازهٔ زمانی را بررسی کنم؟»'
        elif period_str in ('today', 'امروز'):
            ans_text = f'برای {customer_type_desc}، {target_title} ثبت‌شده در امروز یافت نشد.'
        elif period_str in ('this_month', 'این ماه'):
            ans_text = f'برای {customer_type_desc}، {target_title} در این ماه (تا امروز) یافت نشد.'
        elif period_str in ('this_week', 'این هفته'):
            ans_text = f'برای {customer_type_desc}، {target_title} در این هفته (تا امروز) یافت نشد.'
        else:
            ans_text = f'دادهٔ منطبق برای {target_title} در دامنهٔ مجاز یافت نشد.'
        return dict(
            answer=ans_text, kind='prepared_sql',
            sources=[dict(table=spec['physical_name'], type='authorized_sql')],
            provider='system', model='catalog', table=None,
            meta={**meta, 'status': 'done', 'intent': 'DATA', 'entity': entity, 'answer_type': 'aggregate',
                  'response_source': 'prepared_sql', 'request_id': service._request_id,
                  'result_id': None, 'zero_result': True, 'query_executed': True}
        )

    summaries=[' / '.join(str(row.get(k) if row.get(k) is not None else 'نامشخص') for k in ('CustomerName','ticket_count')) if entity=='incident' else ' / '.join(str(row.get(k) if row.get(k) is not None else 'نامشخص') for k in ('CustomerName','TotalAmount','CurrencyName')) for row in rows]
    res_id=None
    if len(rows)==1 and spec.get('id_column') in rows[0]:
        import uuid
        res_id=str(uuid.uuid4()).replace('-','')[:16]
        meta['result_id']=res_id
        meta['row_ids']=[str(rows[0][spec['id_column']])]
    elif len(rows)>1:
        res_id=None
    return envelope(service,entity,rows,fields,meta,'؛ '.join(summaries)+'\n'+explanation,'aggregate',result_id=res_id)

def check_ticket_responses(service, reference, index):
    """Check notes (AnnotationBase), emails (ActivityPointerBase 4202), and phone calls (ActivityPointerBase 4210)."""
    snapshot = service._snapshot
    rid = service._request_id
    if not reference or index is None or not (0 <= index < len(reference.get('row_ids', ()))):
        return limitation(rid, 'incident', 'رکورد تیکت جاری مشخص نیست؛ لطفاً ابتدا تیکت مورد نظر را انتخاب کنید.', 'denied')
    identifier = reference_id(reference, index, snapshot)
    code = snapshot.entity_codes.get('incident', 112)
    spec = snapshot.sources.get('incident')
    if not spec:
        return limitation(rid, 'incident', 'دسترسی به تیکت در تنظیمات کاتالوگ مجاز نیست.', 'denied')
    parent, meta = read(service, 'incident', [spec['id_column']], f'[{spec["id_column"]}] = ?', [identifier], 2)
    if len(parent) != 1:
        return limitation(rid, 'incident', 'به این رکورد دسترسی نداری یا در دامنهٔ مجاز نیست.', 'denied')

    checked_sources = []
    counts = {}
    latest_items = []

    # Source 1: AnnotationBase (Notes)
    if 'annotation' in snapshot.sources:
        checked_sources.append('یادداشت‌ها (AnnotationBase)')
        _, note_table, _ = service._mapping('annotation')
        c_rows, _ = service._execute(f'SELECT COUNT_BIG([AnnotationId]) AS [total_count] FROM {note_table} WHERE [ObjectId] = ? AND [ObjectTypeCode] = ?', [identifier, code], 'annotation', 1)
        cnt = c_rows[0]['total_count'] if c_rows else 0
        counts['یادداشت'] = cnt
        if cnt > 0:
            n_rows, _ = service._execute(f'SELECT TOP 1 [AnnotationId], [Subject], [NoteText], [CreatedOn] FROM {note_table} WHERE [ObjectId] = ? AND [ObjectTypeCode] = ? ORDER BY [CreatedOn] DESC, [AnnotationId] DESC', [identifier, code], 'annotation', 1)
            if n_rows:
                nr = n_rows[0]
                snippet = (nr.get('NoteText') or nr.get('Subject') or 'بدون متن').strip()
                if len(snippet) > 200: snippet = snippet[:200] + '...'
                latest_items.append((nr.get('CreatedOn'), str(nr.get('AnnotationId')), 'یادداشت', snippet))

    # Source 2 & 3: ActivityPointerBase (Emails 4202, Calls 4210)
    if 'activitypointer' in snapshot.sources:
        _, act_table, _ = service._mapping('activitypointer')
        _, parent_table, _ = service._mapping('incident')
        # Emails
        checked_sources.append('ایمیل‌ها (ActivityPointerBase کد ۴۲۰۲)')
        e_sql = f'SELECT COUNT_BIG(a.[ActivityId]) AS [total_count] FROM {act_table} a JOIN {parent_table} p ON a.[RegardingObjectId] = p.[{spec["id_column"]}] AND a.[RegardingObjectTypeCode] = {code} WHERE p.[{spec["id_column"]}] = ? AND a.[ActivityTypeCode] = 4202'
        e_rows, _ = service._execute(e_sql, [identifier], 'activitypointer', 1)
        cnt_e = e_rows[0]['total_count'] if e_rows else 0
        counts['ایمیل'] = cnt_e
        if cnt_e > 0:
            em_sql = f'SELECT TOP 1 a.[ActivityId], a.[Subject], a.[Description], a.[CreatedOn] FROM {act_table} a JOIN {parent_table} p ON a.[RegardingObjectId] = p.[{spec["id_column"]}] AND a.[RegardingObjectTypeCode] = {code} WHERE p.[{spec["id_column"]}] = ? AND a.[ActivityTypeCode] = 4202 ORDER BY a.[CreatedOn] DESC, a.[ActivityId] DESC'
            em_rows, _ = service._execute(em_sql, [identifier], 'activitypointer', 1)
            if em_rows:
                er = em_rows[0]
                from app.services.company_360 import strip_html
                snippet = strip_html(er.get('Description') or er.get('Subject') or 'بدون شرح').strip()
                if len(snippet) > 200: snippet = snippet[:200] + '...'
                latest_items.append((er.get('CreatedOn'), str(er.get('ActivityId')), 'ایمیل', snippet))

        # Calls
        checked_sources.append('تماس‌ها (ActivityPointerBase کد ۴۲۱۰)')
        c_sql = f'SELECT COUNT_BIG(a.[ActivityId]) AS [total_count] FROM {act_table} a JOIN {parent_table} p ON a.[RegardingObjectId] = p.[{spec["id_column"]}] AND a.[RegardingObjectTypeCode] = {code} WHERE p.[{spec["id_column"]}] = ? AND a.[ActivityTypeCode] = 4210'
        c_rows, _ = service._execute(c_sql, [identifier], 'activitypointer', 1)
        cnt_c = c_rows[0]['total_count'] if c_rows else 0
        counts['تماس'] = cnt_c
        if cnt_c > 0:
            call_sql = f'SELECT TOP 1 a.[ActivityId], a.[Subject], a.[Description], a.[CreatedOn] FROM {act_table} a JOIN {parent_table} p ON a.[RegardingObjectId] = p.[{spec["id_column"]}] AND a.[RegardingObjectTypeCode] = {code} WHERE p.[{spec["id_column"]}] = ? AND a.[ActivityTypeCode] = 4210 ORDER BY a.[CreatedOn] DESC, a.[ActivityId] DESC'
            call_rows, _ = service._execute(call_sql, [identifier], 'activitypointer', 1)
            if call_rows:
                cr = call_rows[0]
                from app.services.company_360 import strip_html
                snippet = strip_html(cr.get('Description') or cr.get('Subject') or 'بدون شرح').strip()
                if len(snippet) > 200: snippet = snippet[:200] + '...'
                latest_items.append((cr.get('CreatedOn'), str(cr.get('ActivityId')), 'تماس', snippet))

    total_cnt = sum(counts.values())
    counts_desc = '؛ '.join(f'{k}: {v}' for k, v in counts.items())
    if total_cnt == 0:
        ans_text = f'برای این تیکت هیچ پاسخ، یادداشت، ایمیل یا تماسی ثبت نشده است ({counts_desc}).'
        return dict(
            answer=ans_text, kind='prepared_sql',
            sources=[dict(table='ActivityPointerBase', type='authorized_sql'), dict(table='AnnotationBase', type='authorized_sql')],
            provider='system', model='catalog', table=None,
            meta={**meta, 'status': 'done', 'intent': 'DATA', 'entity': 'incident', 'answer_type': 'detail',
                  'response_source': 'prepared_sql', 'request_id': rid, 'checked_sources': checked_sources,
                  'counts': counts, 'zero_result': True, 'query_executed': True}
        )

    from datetime import datetime
    def sort_key(item):
        dt = item[0]
        if dt is None: return datetime.min
        if isinstance(dt, str):
            try: return datetime.fromisoformat(dt.replace('Z', '+00:00'))
            except Exception: return datetime.min
        return dt

    latest_items.sort(key=sort_key, reverse=True)
    best = latest_items[0]
    from app.sql_agent.temporal_contract import format_temporal_display
    time_str = format_temporal_display(best[0], is_date_only=False) if best[0] else 'نامشخص'

    ans_text = (
        f'بررسی منابع مرتبط با این تیکت انجام شد ({counts_desc}).\n'
        f'آخرین مورد ثبت‌شده: نوع «{best[2]}»، زمان ثبت بر مبنای CreatedOn: {time_str} (ساعت تهران و تاریخ شمسی)، شناسه: {best[1]}.\n'
        f'خلاصه (دادهٔ غیرقابل اعتماد): {best[3]}\n'
        f'توجه: وجود ردیف در ActivityPointerBase به‌تنهایی اثبات ارسال موفق، محتوای کامل یا پاسخ قطعی پشتیبانی نیست؛ جهت و وضعیت از این منبع احراز نشده است.'
    )
    return dict(
        answer=ans_text, kind='prepared_sql',
        sources=[dict(table='ActivityPointerBase', type='authorized_sql'), dict(table='AnnotationBase', type='authorized_sql')],
        provider='system', model='catalog', table=None,
        meta={**meta, 'status': 'done', 'intent': 'DATA', 'entity': 'incident', 'answer_type': 'detail',
              'response_source': 'prepared_sql', 'request_id': rid, 'checked_sources': checked_sources,
              'counts': counts, 'latest_type': best[2], 'latest_id': best[1], 'query_executed': True}
    )

def bound_record_text(p,reference,index,service):
    snapshot=service._snapshot;rid=service._request_id;entity=p['entity']
    identifier=reference_id(reference,index,snapshot)
    if entity!=reference['entity'] or entity not in ('incident','lead','opportunity','quote','salesorder','invoice','account','contact'):
        raise CatalogConfigError('خواندن متن باید به همان رکورد مجاز متصل باشد.')
    spec=snapshot.sources[entity];parent,meta=read(service,entity,[spec['id_column']],'['+spec['id_column']+'] = ?',[identifier],2)
    if len(parent)!=1:
        return limitation(rid,entity,'به این رکورد دسترسی نداری یا در دامنهٔ مجاز نیست.','denied')
    code=snapshot.entity_codes.get(entity)
    if type(code) is not int:raise CatalogConfigError('کد نوع موجودیت تأیید نشده است.')
    if p['requested_field']=='notes':
        if not any(r['from']=='annotation' and r['to']==entity and r.get('polymorphic',{}).get('to_type_value') in (code,str(code)) for r in snapshot.relationships):
            return limitation(rid,entity,'رابطهٔ یادداشت به این موجودیت پشتیبانی نمی‌شود.','unsupported')
        source='annotation';fields=['AnnotationId','Subject','NoteText','CreatedOn']
        limit=1 if p.get('limit') in (1,'limit:1') else 20
        rows,extra=read(service,source,fields,'[ObjectId] = ? AND [ObjectTypeCode] = ?',[identifier,code],limit,'[CreatedOn] DESC,[AnnotationId] DESC')
        explanation=f'یادداشت‌های همین ID و نوع رکورد از منبع مجاز، با ترتیب زمان و شناسه؛ حداکثر{limit} ردیف. پوشش همهٔ یادداشت‌های Dynamics احراز نشده است.'
        activity_noun='یادداشتی';activity_title='یادداشت‌های مرتبط'
    else:
        source='activitypointer'
        contract=snapshot.owner_decisions.get('bound_activity_read_v1') or {}
        req_field=p['requested_field']
        if req_field=='emails':
            type_code=contract.get('email_type_code',4202)
            activity_title='ایمیل‌های مرتبط'
            activity_noun='ایمیلی'
        elif req_field=='calls':
            type_code=contract.get('call_type_code',4210)
            activity_title='تماس‌های مرتبط'
            activity_noun='تماسی'
        else:
            return limitation(rid,entity,'این فیلد پشتیبانی نمی‌شود.','unsupported')
        if source not in snapshot.sources or not any(r['from']==source and r['to']==entity and r.get('polymorphic',{}).get('to_type_value') in (code,str(code)) for r in snapshot.relationships):
            return limitation(rid,entity,'رابطه و مجوز این فعالیت پشتیبانی نمی‌شود.','unsupported')
        fields=['ActivityId','Subject','Description','CreatedOn','ActivityTypeCode']
        _,activity,_=service._mapping(source);_,parent_table,_=service._mapping(entity)
        limit=1 if p.get('limit') in (1,'limit:1') else 20
        sql='SELECT TOP '+str(limit)+' '+','.join('a.['+c+']' for c in fields)+' FROM '+activity+' a JOIN '+parent_table+' p ON a.[RegardingObjectId]=p.['+spec['id_column']+'] AND a.[RegardingObjectTypeCode]='+str(code)+' WHERE p.['+spec['id_column']+']=? AND a.[ActivityTypeCode]=? ORDER BY a.[CreatedOn] DESC,a.[ActivityId] DESC'
        rows,extra=service._execute(sql,[identifier,type_code],source,limit)
        from app.services.company_360 import strip_html
        for r in rows:
            if 'Description' in r and r['Description'] is not None:
                cleaned=strip_html(r['Description'])
                r['Description']=cleaned[:1500] if len(cleaned)>1500 else cleaned
        if req_field == 'calls':
            explanation=f'فقط آخرین فعالیت‌های {activity_noun} مرتبط با همین ID و نوع رکورد از ActivityPointerBase؛ حداکثر {limit} ردیف با ترتیب زمان و شناسه. جهت و وضعیت تماس از این منبع احراز نشده است.'
        else:
            explanation=f'فقط آخرین فعالیت‌های {activity_noun} مرتبط با همین ID و نوع رکورد از ActivityPointerBase؛ حداکثر {limit} ردیف با ترتیب زمان و شناسه. جزئیات اختصاصی فرستنده/گیرنده از EmailBase خوانده نشده‌اند.'
    if not rows:
        target_name='تیکت' if entity=='incident' else 'حساب' if entity=='account' else 'رکورد'
        item_name='یادداشتی' if source=='annotation' else activity_noun
        explanation=f'در این {target_name} {item_name} پیدا نشد. '+explanation
        return envelope(service,entity,[],[],meta,explanation,'detail',[],reference['result_id'])
    extra['limit_reached']=len(rows)>=limit
    related_table=dict(title=activity_title,entity=source,**table_for(rows,fields,snapshot.sources[source],extra))
    return envelope(service,entity,parent,[spec['id_column']],meta,explanation,'detail',[related_table],reference['result_id'])
