"""Bounded internal tools for the shared owner agent; no provider or new grants."""
import re
import time
from app.core.text_normalization import normalize_text
from app.sql_agent.catalog import CatalogConfigError
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.incident_states import requested, resolve
from app.sql_agent.incident_natural import policy_for, order_sql
from app.sql_agent.formatter import prepared_display

def customer_followup(question):
    """The existing closed follow-up grammar, shared with agent admission."""
    q = normalize_text(question).strip(' ؟?!.،,')
    return bool(re.fullmatch(
        r'(?:فقط )?(?:بازها|باز|فعال|بسته|بسته ها|لغو|لغو شده|لغوشده)|'
        r'(?:لیست کن|نمایش بده|نشان بده)|'
        r'(?:(?:همان|همین) فهرست را )?(?:بر اساس|براساس) اولویت مرتب کن', q))


def customer_read(question, plan, match, snapshot, settings, executor, rid, cancel_event=None):
    """The original exact resolver owns identity. Only explicit follow-ups reuse scope."""
    q = normalize_text(question).strip(' ؟?!.،,')
    previous = getattr(plan, 'sql', None) or {}
    bound = previous.get('bound_customer')
    typed=previous.get('typed_followup')
    if typed is not None and (set(typed)!={'operation','status','sort'} or typed['operation'] not in ('list','count')
            or typed['status'] not in ('preserve','open') or typed['sort'] not in ('none','created','priority')):
        raise CatalogConfigError('طرح پیگیری مشتری معتبر نیست.')
    followup = customer_followup(question) or typed is not None
    initial = match and match.get('method') in ('count_customer_incidents', 'list_customer_incidents')
    if not initial and not (followup and bound):
        return None
    service = CatalogIncidentSqlService(settings, snapshot, executor, rid, cancel_event=cancel_event)
    intents = requested(question)
    if typed and typed['status']=='open':intents=intents|{'open'}
    if initial:
        name = match['name']
        intents={match['state_intent']} if match.get('state_intent') else {'open'} if match.get('open_only') else set()
        codes = resolve(snapshot.sources['incident'], intents)
        resolved, details = service._resolve_customer_reference(name, account_only=True, require_created=True)
        if resolved is None:
            return dict(answer='مشتری یکتای مجاز پیدا نشد؛ فهرست عمومی جایگزین نشد.',
                kind='clarification', sources=[], provider='system', model='',
                meta=dict(status='clarify', reason=details.get('resolution', 'customer_unresolved'),
                          query_executed=False, entity='incident')), None
        cid, ctype, name = resolved
        bound = dict(id=cid, type=ctype, name=name)
        operation = 'count' if match['method'].startswith('count') else 'list'
        limit = min(match.get('limit') or 10, settings.sql_agent_max_rows)
        sort = 'created'
    else:
        if (time.time() - previous.get('created_at', 0) > 900 or
                previous.get('catalog_version') != snapshot.catalog_version or
                previous.get('semantic_version') != snapshot.semantic_version):
            raise CatalogConfigError('دامنهٔ مشتری منقضی یا نسخهٔ آن تغییر کرده است.')
        # Re-prove unique identity/permission/freshness. Never trust a client ID.
        resolved, details = service._resolve_customer_reference(bound['name'], account_only=True, require_created=True)
        if resolved is None or resolved[:2] != (bound['id'], bound['type']):
            raise CatalogConfigError('مرجع مشتری دیگر یکتا و قابل استفاده نیست.')
        cid, ctype, name = resolved
        codes = resolve(snapshot.sources['incident'], intents) if intents else tuple(previous.get('state_codes', ()))
        operation = typed['operation'] if typed else 'list'
        limit = min(previous.get('limit') or 10, settings.sql_agent_max_rows)
        sort = (typed['sort'] if typed and typed['sort']!='none' else
                'priority' if 'اولویت' in q else previous.get('sort_by', 'created'))
    spec = snapshot.sources['incident'];policy = policy_for(snapshot)
    fields = list(policy['list_fields'])
    for field in ('IncidentId', 'CustomerId', 'CustomerIdType'):
        if field not in spec['columns']:raise CatalogConfigError('ستون لازم برای دامنهٔ مشتری فعال نیست.')
    _, source, _ = service._mapping('incident')
    params = [cid, ctype]
    where = '[CustomerId] = ? AND [CustomerIdType] = ?'
    if codes:
        where += ' AND [StateCode] IN (' + ','.join('?' for _ in codes) + ')';params.extend(codes)
    count = operation == 'count'
    columns = ['total_count'] if count else fields
    sql = ('SELECT COUNT_BIG([IncidentId]) AS [total_count]' if count else
           'SELECT TOP ' + str(limit) + ' ' + ', '.join('[' + c + ']' for c in fields))
    sql += ' FROM ' + source + ' WHERE ' + where
    if not count:
        from types import SimpleNamespace
        sql += ' ORDER BY ' + order_sql(SimpleNamespace(sort_by=sort), policy)
    rows, meta = service._execute(sql, params, 'incident', 1 if count else limit)
    if count and (len(rows) != 1 or type(rows[0].get('total_count')) is not int or rows[0]['total_count'] < 0):
        raise ValueError('INVALID_COUNT_RESULT')
    scope = dict(question=question, entity='incident', operation=operation, bound_customer=bound,
        state_codes=list(codes), limit=10 if count else limit, sort_by=sort, refinable=False, created_at=time.time(),
        catalog_version=snapshot.catalog_version, semantic_version=snapshot.semantic_version,
        predicates=[dict(column='StateCode', operator='in', values=list(codes))] if codes else [],
        filters=['مشتری انتخاب‌شده'] + (['وضعیت تأییدشده'] if codes else []))
    return dict(answer=('تعداد تیکت‌های مشتری انتخاب‌شده: ' + str(rows[0]['total_count']) if count else
                       'فهرست تیکت‌های مشتری انتخاب‌شده؛ ' + str(len(rows)) + ' رکورد نمایش داده شد.'),
        kind='prepared_sql', sources=[], provider='system', model='catalog',
        table=dict(columns=columns, rows=rows, **prepared_display(columns, rows, spec, {c:c for c in columns})),
        meta={**meta, 'status':'done', 'entity':'incident', 'answer_type':operation,
              'context_projection':{c:c for c in columns}, 'sort_by':sort,
              'response_source':'prepared_sql', 'request_id':rid}), scope

def sales_read(request, snapshot, settings, executor, rid, cancel_event=None):
    if request.entity not in ('opportunity', 'lead','account') or request.issue or request.grouping:
        return None
    if request.entity=='account' and request.operation!='list':return None
    if request.operation not in ('count','list') or any(p.operator not in ('in','=') for p in request.predicates):
        return None
    from sqlglot import parse_one, exp
    from app.sql_agent.semantic_request import validate_semantics
    spec = snapshot.sources[request.entity]
    service = CatalogIncidentSqlService(settings, snapshot, executor, rid, cancel_event=cancel_event)
    _, source, _ = service._mapping(request.entity)
    params=[];where=[]
    for p in request.predicates:
        where.append('['+p.column+'] IN ('+','.join('?' for _ in p.values)+')');params.extend(p.values)
    count=request.operation=='count';limit=min(request.limit or 10, settings.sql_agent_max_rows)
    columns=['total_count'] if count else list(dict.fromkeys(c for c in (spec['id_column'],
        spec.get('semantic',{}).get('name_column'),spec.get('semantic',{}).get('title_column'),
        'StateCode','StatusCode','CreatedOn') if c in spec['columns']))
    sql=('SELECT COUNT_BIG(['+spec['id_column']+']) AS [total_count]' if count else
         'SELECT TOP '+str(limit)+' '+', '.join('['+c+']' for c in columns))+' FROM '+source
    if where:sql+=' WHERE '+' AND '.join(where)
    if not count:sql+=' ORDER BY '+('['+request.order_column+'] DESC, ' if request.order_column else '')+'['+spec['id_column']+'] DESC'
    values=iter(params)
    proof=parse_one(sql,read='tsql').transform(lambda n:exp.Literal.number(next(values)) if isinstance(n,exp.Placeholder) else n)
    validate_semantics(proof.sql(dialect='tsql'),request,snapshot)
    rows,meta=service._execute(sql,params,request.entity,1 if count else limit)
    if count and (len(rows)!=1 or type(rows[0].get('total_count')) is not int or rows[0]['total_count']<0):raise ValueError('INVALID_COUNT_RESULT')
    return dict(answer='تعداد رکوردهای منطبق: '+str(rows[0]['total_count']) if count else
                ('فهرست مشتریان حقوقی در دامنهٔ مجاز؛ حداکثر '+str(limit)+' رکورد.' if request.entity=='account' else 'فهرست محدود رکوردهای منطبق.'),
        kind='prepared_sql',sources=[],provider='system',model='catalog',
        table=dict(columns=columns,rows=rows,**prepared_display(columns,rows,spec,{c:c for c in columns})),
        meta={**meta,'status':'done','entity':request.entity,'answer_type':request.operation,
              'response_source':'prepared_sql','request_id':rid,'context_projection':{c:c for c in columns}})
