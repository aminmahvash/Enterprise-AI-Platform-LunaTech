"""Typed, parameterized owner sales reads. No generated SQL or currency conversion."""
from datetime import datetime
import time
from app.sql_agent.catalog import CatalogConfigError, require_pilot_data_access
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display

HEADERS={'quote':('پیش‌فاکتور','quotedetail','QuoteId'),
         'salesorder':('سفارش فروش','salesorderdetail','SalesOrderId'),
         'invoice':('فاکتور','invoicedetail','InvoiceId')}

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
    return dict(answer=answer,kind='prepared_sql',sources=[dict(table=spec['physical_name'],type='authorized_sql')],provider='system',model='catalog',
        table=table_for(rows,fields,spec,meta),meta={**meta,'status':'done','intent':'DATA','entity':entity,'answer_type':kind,
        'response_source':'prepared_sql','request_id':service._request_id,'context_projection':{c:c for c in fields},
        'sort_by':'created_desc','related_tables':related or [],'result_id':result_id,'warnings':warnings})

def detail(reference,index,snapshot,settings,executor,rid,cancel_event=None):
    identifier=reference_id(reference,index,snapshot);entity=reference['entity'];spec=snapshot.sources[entity]
    service=service_for(snapshot,settings,executor,rid,cancel_event)
    fields=list(spec['columns']);rows,meta=read(service,entity,fields,'['+spec['id_column']+'] = ?',[identifier],2)
    if len(rows)!=1:raise CatalogConfigError('رکورد جاری دیگر یکتا یا قابل خواندن نیست.')
    related=[];answer='اطلاعات ثبت‌شدهٔ همان '+HEADERS[entity][0]+' و اقلام مرتبط با شناسهٔ آن.'
    child,fk=HEADERS[entity][1:];child_spec=snapshot.sources[child]
    child_fields=list(child_spec['columns'])
    items,imeta=read(service,child,child_fields,'['+fk+'] = ?',[identifier],20,
        '[LineItemNumber],['+child_spec['id_column']+']' if 'LineItemNumber' in child_fields else None)
    related.append(dict(title='اقلام همین سند؛ حداکثر ۲۰ ردیف',entity=child,**table_for(items,child_fields,child_spec,imeta)))
    currencies=labels(service,'transactioncurrency',[rows[0].get('TransactionCurrencyId'),*[r.get('TransactionCurrencyId') for r in items]],
        ['TransactionCurrencyId','ISOCurrencyCode','CurrencyName','CurrencyPrecision'])
    if currencies:related.append(dict(title='ارز ثبت‌شده؛ بدون تبدیل',entity='transactioncurrency',columns=list(currencies[0]),rows=currencies))
    money=rows[0].get('TotalAmount');currency=next((r.get('ISOCurrencyCode') or r.get('CurrencyName') for r in currencies if str(r['TransactionCurrencyId'])==str(rows[0].get('TransactionCurrencyId'))),'ارز نامشخص')
    number=rows[0].get({'quote':'QuoteNumber','salesorder':'OrderNumber','invoice':'InvoiceNumber'}[entity]) or rows[0].get('Name') or 'بدون شماره نمایشی'
    answer=HEADERS[entity][0]+' '+str(number)+'؛ مبلغ ثبت‌شده '+str(money)+' '+str(currency)+'؛ '+str(len(items))+' قلم در خروجی'+(' محدودشده.' if imeta.get('truncated') else '.')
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
    if len(rows)!=1:return None
    return rows[0][key]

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
        for entity in HEADERS:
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
    s=snapshot.sources[target];fs=list(s['columns']) if target=='opportunity' else [c for c in [s['id_column'],'Name','CreatedOn','TotalAmount','TransactionCurrencyId'] if c in s['columns']]
    if edge['from']==target:where='['+edge['from_column']+'] = ?';params=[identifier]
    else:
        source_spec=snapshot.sources[origin]
        values,_=read(service,origin,[source_spec['id_column'],edge['from_column']],'['+source_spec['id_column']+'] = ?',[identifier],2)
        if len(values)!=1:raise CatalogConfigError('مرجع رابطه معتبر نیست.')
        where='['+edge['to_column']+'] = ?';params=[values[0].get(edge['from_column'])]
    rows,meta=read(service,target,fs,where,params,20,'[CreatedOn] DESC,['+s['id_column']+'] DESC')
    return envelope(service,target,rows,fs,meta,'رکوردهای مرتبط فقط از رابطهٔ '+edge['name']+'؛ حداکثر ۲۰ ردیف.')

def answer(p,snapshot,settings,executor,rid,cancel_event=None,reference=None,index=None):
    entity=p['entity'];service=service_for(snapshot,settings,executor,rid,cancel_event)
    if p['requested_field'] in ('related','sales_documents'):
        return related(reference,index,entity,snapshot,settings,executor,rid,cancel_event,p['requested_field']=='sales_documents'),None
    if entity=='account' and p['name'] and p['role']=='customer' and p['requested_field'] in ('default','description'):
        identifier=resolve_name(service,p)
        if identifier is None:return limitation(rid,entity,'مشتری یکتای مجاز پیدا نشد؛ نام دقیق یا شناسه لازم است.'),None
        spec=snapshot.sources[entity];fields=list(spec['columns']);rows,meta=read(service,entity,fields,'[AccountId] = ?',[identifier],2)
        return envelope(service,entity,rows,fields,meta,'اطلاعات ثبت‌شدهٔ همان مشتری حقوقی، با تطبیق دقیق نام.','list'),None
    if entity not in HEADERS:return None,None
    spec=snapshot.sources[entity];where=[];params=[]
    if p['name']:
        if p['role'] not in ('customer','owner'):return limitation(rid,entity,'نقش نام باید مشتری یا مالک باشد.'),None
        identifier=resolve_name(service,p)
        if identifier is None:return limitation(rid,entity,'نام در نقش انتخابی یکتا یا قابل خواندن نیست.'),None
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
    if p.get('date_start'):
        where+=['[CreatedOn] >= ?','[CreatedOn] < ?'];params.extend([datetime.fromisoformat(p['date_start']),datetime.fromisoformat(p['date_end'])])
    elif p['date_period']!='none':return limitation(rid,entity,'برای سند فروش، بازه صریح ISO روی زمان خام CreatedOn لازم است؛ timezone واقعی منبع تأیید نشده است.','unsupported'),None
    if p['priority']!='preserve':return limitation(rid,entity,'فیلتر اولویت این سند پشتیبانی نشده است.','unsupported'),None
    _,source,_=service._mapping(entity);predicate=' WHERE '+' AND '.join(where) if where else ''
    operation=p['operation'];limit=min(p['limit'] or 10,20)
    if operation=='count':
        rows,meta=service._execute('SELECT COUNT_BIG(['+spec['id_column']+']) AS [total_count] FROM '+source+predicate,params,entity,1)
        if len(rows)!=1 or type(rows[0].get('total_count')) is not int:raise CatalogConfigError('نتیجه شمارش معتبر نیست.')
        data=envelope(service,entity,rows,['total_count'],meta,'تعداد دقیق '+HEADERS[entity][0]+' منطبق: '+str(rows[0]['total_count']),'count')
    elif operation=='sum':
        rows,meta=service._execute('SELECT [TransactionCurrencyId],SUM([TotalAmount]) AS [total_amount],COUNT_BIG(['+spec['id_column']+']) AS [document_count] FROM '+source+predicate+' GROUP BY [TransactionCurrencyId] ORDER BY [TransactionCurrencyId]',params,entity,20)
        meta['limit_reached']=len(rows)>=20
        currencies=labels(service,'transactioncurrency',[r.get('TransactionCurrencyId') for r in rows],['TransactionCurrencyId','ISOCurrencyCode','CurrencyName','CurrencyPrecision'])
        extra=[dict(title='ارزهای ثبت‌شده',entity='transactioncurrency',columns=list(currencies[0]),rows=currencies)] if currencies else []
        names={str(r['TransactionCurrencyId']):r.get('ISOCurrencyCode') or r.get('CurrencyName') for r in currencies}
        summary='؛ '.join(str(r['total_amount'])+' '+str(names.get(str(r.get('TransactionCurrencyId')),'ارز نامشخص'))+' برای '+str(r['document_count'])+' سند' for r in rows) or 'سند منطبق وجود ندارد.'
        data=envelope(service,entity,rows,['TransactionCurrencyId','total_amount','document_count'],meta,summary+'\nجمع TotalAmount در سطح هدر و جدا برای هر TransactionCurrencyId؛ بدون join اقلام و بدون تبدیل ارز. مالیات، تخفیف و حمل دوباره به این مبلغ افزوده نشده‌اند.','aggregate',extra)
    elif operation=='list':
        fields=[c for c in [spec['id_column'],'Name',{'quote':'QuoteNumber','salesorder':'OrderNumber','invoice':'InvoiceNumber'}[entity],'CreatedOn','StateCode','StatusCode','CustomerId','OwnerId','TotalAmount','TransactionCurrencyId'] if c in spec['columns']]
        rows,meta=read(service,entity,fields,' AND '.join(where),params,limit,'[CreatedOn] DESC,['+spec['id_column']+'] DESC')
        data=envelope(service,entity,rows,fields,meta,'فهرست '+HEADERS[entity][0]+' منطبق؛ حداکثر '+str(limit)+' رکورد، با ترتیب زمان ایجاد و شناسه.')
    else:return limitation(rid,entity,'عملیات این سند پشتیبانی نشده است.','unsupported'),None
    if p.get('date_start'):data['answer']+='\nبازه روی زمان خام CreatedOn است: شروع شامل و پایان خارج؛ تبدیل timezone اعمال نشده است.'
    scope=dict(entity=entity,operation=operation,document_request=dict(p),created_at=time.time(),
               catalog_version=snapshot.catalog_version,semantic_version=snapshot.semantic_version,limit=limit)
    return data,scope

def limitation(rid,entity,text,status='clarify'):
    return dict(answer=text,kind='clarification',sources=[],provider='system',model='catalog',meta=dict(status=status,reason='sales_contract_unavailable',entity=entity,query_executed=False,request_id=rid))
