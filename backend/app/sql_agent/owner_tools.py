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
        r'(?:لیست کن|نمایش بده|نشان بده|نشون بده|'
        r'(?:(?:\d+|[۰-۹]+)\s*(?:تای\s*اول[و|رو]?|تا|تاشو|تا رو|تاش رو)?\s*)?'
        r'(?:لیست|فهرست)?(?:ش|اش|شو)?(?:\s*(?:رو|را))?\s*(?:نشان\s*بده|نشون\s*بده|نمایش\s*بده|بیار))|'
        r'(?:(?:همان|همین) فهرست را )?(?:بر اساس|براساس) اولویت مرتب کن', q))


def customer_read(question, plan, match, snapshot, settings, executor, rid, cancel_event=None):
    """The original exact resolver owns identity. Only explicit follow-ups reuse scope."""
    q = normalize_text(question).strip(' ؟?!.،,')
    previous = getattr(plan, 'sql', None) or {}
    bound = previous.get('bound_customer')
    typed=previous.get('typed_followup')
    if typed is not None and (set(typed)!={'operation','status','sort'} or typed['operation'] not in ('list','count')
            or typed['status'] not in ('preserve','open') or typed['sort'] not in ('none','created','created_asc','created_desc','priority','amount_desc','amount_asc')):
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
            cands = details.get('candidates', [])
            has_more = details.get('has_more', False)
            if cands:
                c_names = [c['name'] for c in cands]
                msg = 'چند مشتری با این نام یافت شد؛ لطفاً مشخص کنید: ' + '، '.join(c_names)
                if has_more: msg += ' (و گزینه‌های دیگر؛ لطفاً نام دقیق‌تر را مشخص کنید).'
            else:
                msg = 'مشتری یکتای مجاز پیدا نشد؛ فهرست عمومی جایگزین نشد.'
            return dict(answer=msg,
                kind='clarification', sources=[], provider='system', model='',
                meta=dict(status='clarify', reason=details.get('resolution', 'customer_unresolved'),
                          query_executed=False, entity='incident', candidates=cands)), None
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
        if previous.get('operation') == 'count' and operation == 'list':
            limit = min(10, settings.sql_agent_max_rows)
        else:
            limit = min(previous.get('limit') or 10, settings.sql_agent_max_rows)
        m_num = re.search(r'(\d+)\s*(?:تای\s*اول|تا)', q)
        if m_num:
            limit = min(int(m_num.group(1)), settings.sql_agent_max_rows)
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
    raw_bounds = (match or {}).get('bounds') or previous.get('bounds')
    period = (match or {}).get('date_period') or previous.get('date_period')
    if not raw_bounds and period and period != 'none':
        from app.sql_agent.temporal_contract import temporary_incident_bounds
        raw_bounds = temporary_incident_bounds(period)
    if raw_bounds:
        where += ' AND [CreatedOn] >= ? AND [CreatedOn] < ?'
        params.extend(raw_bounds)
    count = operation == 'count'
    columns = ['total_count'] if count else fields
    sql = ('SELECT COUNT_BIG([IncidentId]) AS [total_count]' if count else
           'SELECT TOP ' + str(limit) + ' ' + ', '.join('[' + c + ']' for c in fields) + ', COUNT_BIG(*) OVER() AS [_full_count]')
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
    cr_full_cnt = None
    if not count and rows and '_full_count' in rows[0]:
        cr_full_cnt = rows[0].get('_full_count')
        for r in rows: r.pop('_full_count', None)
    cr_limit_desc = f' (نمایش {len(rows)} از {cr_full_cnt})' if cr_full_cnt is not None else f'؛ {len(rows)} رکورد نمایش داده شد.'
    table_dict = dict(columns=columns, rows=rows, **prepared_display(columns, rows, spec, {c:c for c in columns}))
    if not count:
        table_dict['footnote'] = f'(نمایش {len(rows)} از {cr_full_cnt})' if cr_full_cnt is not None else (f'(نمایش {len(rows)} مورد اول)' if len(rows) >= limit else f'(نمایش {len(rows)} رکورد)')
    cust_name = bound.get('name', 'انتخاب‌شده') if bound else 'انتخاب‌شده'
    return dict(answer=('تعداد تیکت‌های مشتری ' + cust_name + ': ' + str(rows[0]['total_count']) if count else
                       'فهرست تیکت‌های مشتری ' + cust_name + cr_limit_desc),
        kind='prepared_sql', sources=[], provider='system', model='catalog',
        table=table_dict,
        meta={**meta, 'status':'done', 'entity':'incident', 'answer_type':operation,
              'context_projection':{c:c for c in columns}, 'sort_by':sort,
              'response_source':'prepared_sql', 'request_id':rid}), scope

def sales_read(request, snapshot, settings, executor, rid, cancel_event=None,*,raw_bounds=None,semantic_request=False):
    if request.entity not in ('incident','opportunity', 'lead','account') or request.issue or request.grouping:
        return None
    if request.entity=='incident' and not semantic_request:return None
    if request.entity=='account' and request.operation!='list' and not semantic_request:return None
    if request.operation not in ('count','list','sum') or any(p.operator not in ('in','=','like') for p in request.predicates):
        return None
    from sqlglot import parse_one, exp
    from app.sql_agent.semantic_request import validate_semantics
    spec = snapshot.sources[request.entity]
    service = CatalogIncidentSqlService(settings, snapshot, executor, rid, cancel_event=cancel_event)
    _, source, _ = service._mapping(request.entity)
    params=[];where=[]
    for p in request.predicates:
        if p.column not in spec['columns'] or not p.values:raise CatalogConfigError('قید مجاز نیست.')
        if p.operator == 'like':
            where.append('['+p.column+'] LIKE ?')
            params.append(p.values[0])
        elif p.operator == '=' and len(p.values) == 1:
            where.append('['+p.column+'] = ?')
            params.append(p.values[0])
        else:
            where.append('['+p.column+'] IN ('+','.join('?' for _ in p.values)+')')
            params.extend(p.values)
    if raw_bounds is not None:
        if request.entity not in ('incident','opportunity','lead') or spec.get('column_metadata',{}).get('CreatedOn',{}).get('data_type')!='datetime':raise CatalogConfigError('قرارداد تاریخ منبع معتبر نیست.')
        where.extend(('[CreatedOn] >= ?','[CreatedOn] < ?'));params.extend(raw_bounds)
    count = request.operation in ('count', 'sum')
    incident_list = request.entity == 'incident' and not count
    default_limit = settings.sql_agent_max_rows if incident_list else 10
    limit = min(request.limit or default_limit, settings.sql_agent_max_rows)
    columns=['total_count'] if count else list(dict.fromkeys(c for c in (spec['id_column'],
        spec.get('semantic',{}).get('name_column'),spec.get('semantic',{}).get('title_column'),
        'EstimatedValue','TotalAmount','StateCode','StatusCode','CreatedOn') if c in spec['columns']))
    if request.entity=='incident' and not count:columns=list(policy_for(snapshot)['list_fields'])
    if request.operation == 'sum':
        sum_col = 'EstimatedValue' if 'EstimatedValue' in spec['columns'] else 'TotalAmount'
        sql = 'SELECT SUM(['+sum_col+']) AS [total_amount], COUNT_BIG(['+spec['id_column']+']) AS [total_count] FROM '+source
    elif count:
        sql = 'SELECT COUNT_BIG(['+spec['id_column']+']) AS [total_count] FROM '+source
    else:
        sql = 'SELECT TOP ('+str(limit)+') '+', '.join('['+c+']' for c in columns)+', COUNT_BIG(*) OVER() AS [_full_count] FROM '+source
    if where:sql+=' WHERE '+' AND '.join(where)
    if not count:
        if request.entity == 'incident':
            order_clause = order_sql(request, policy_for(snapshot))
        elif request.sort_by in ('amount_desc', 'largest') or (request.order_column == 'EstimatedValue' and request.sort_by not in ('amount_asc', 'smallest')):
            order_clause = f'[EstimatedValue] DESC, [{spec["id_column"]}] DESC'
        elif request.sort_by in ('amount_asc', 'smallest'):
            order_clause = f'[EstimatedValue] ASC, [{spec["id_column"]}] ASC'
        elif request.sort_by in ('created_asc', 'oldest'):
            order_clause = f'[{request.order_column or "CreatedOn"}] ASC, [{spec["id_column"]}] ASC'
        else:
            order_clause = (('[' + request.order_column + '] DESC, ' if request.order_column else '') + '[' + spec['id_column'] + '] DESC')
        sql += ' ORDER BY ' + order_clause
    def _fmt_lit(v):
        if hasattr(v, 'isoformat'): return f"'{v.isoformat()}'"
        elif isinstance(v, (int, float)): return str(v)
        elif isinstance(v, str): return "'" + v.replace("'", "''") + "'"
        return f"'{v}'"
    concrete_sql = sql
    for _p in params: concrete_sql = concrete_sql.replace('?', _fmt_lit(_p), 1)
    proof = parse_one(concrete_sql, read='tsql')
    # The native validator always validates the prepared statement. Date bounds
    # have their own closed typed contract, not an unverified storage-UTC claim.
    if raw_bounds:
        from dataclasses import replace
        request=replace(request,date_column='CreatedOn',start_date=raw_bounds[0].isoformat(),end_date=raw_bounds[1].isoformat())
    validate_semantics(proof.sql(dialect='tsql'),request,snapshot)
    rows,meta=service._execute(sql,params,request.entity,1 if count else limit)
    if request.operation == 'count' and (len(rows)!=1 or type(rows[0].get('total_count')) is not int or rows[0]['total_count']<0):raise ValueError('INVALID_COUNT_RESULT')
    full_count = None
    if not count and rows:
        if '_full_count' in rows[0]:
            full_count = rows[0].get('_full_count')
            for r in rows:
                r.pop('_full_count', None)
        for row in rows:
            for pred in request.predicates:
                if pred.column in row and pred.operator in ('in', '=') and row[pred.column] not in pred.values:
                    raise ValueError(f'RESULT_STATUS_MISMATCH: فیلتر وضعیت {pred.column} با رکورد تطابق ندارد.')
        if len(rows) > 1:
            if request.sort_by in ('amount_desc', 'largest') and 'EstimatedValue' in rows[0]:
                try:
                    v_first = float(rows[0].get('EstimatedValue') or 0)
                    v_last = float(rows[-1].get('EstimatedValue') or 0)
                except (ValueError, TypeError):
                    v_first, v_last = 0.0, 0.0
                if v_first < v_last:
                    raise ValueError('RESULT_ORDER_MISMATCH: جهت مرتب‌سازی نزولی مبلغ با نتایج تطابق ندارد.')
            elif request.sort_by in ('created_asc', 'oldest') and 'CreatedOn' in rows[0]:
                if str(rows[0].get('CreatedOn', '')) > str(rows[-1].get('CreatedOn', '')):
                    raise ValueError('RESULT_ORDER_MISMATCH: جهت مرتب‌سازی صعودی زمان با نتایج تطابق ندارد.')
    if request.operation == 'sum':
        try:
            total_val = float(rows[0].get('total_amount') or 0)
        except (ValueError, TypeError):
            total_val = 0.0
        cnt = rows[0].get('total_count') or 0
        answer_text = f'مبلغ کل فرصت‌های منطبق: {total_val:,.0f} ریال (برای {cnt} رکورد).'
        return dict(answer=answer_text, kind='prepared_sql', sources=[], provider='system', model='catalog',
                    table=dict(columns=['total_amount', 'total_count'], rows=rows, **prepared_display(['total_amount', 'total_count'], rows, spec, {'total_amount':'مبلغ کل (ریال)', 'total_count':'تعداد'})),
                    meta={**meta, 'status':'done', 'entity':request.entity, 'answer_type':'aggregate', 'total_amount':total_val, 'total_count':cnt, 'request_id':rid})
    if not count and not rows:
        entity_label = 'تیکتی' if request.entity == 'incident' else ('فرصت تجاری‌ای' if request.entity == 'opportunity' else ('سرنخی' if request.entity == 'lead' else 'رکوردی'))
        answer_text = f'هیچ {entity_label} با شرایط درخواستی در دامنهٔ مجاز یافت نشد.'
        return dict(answer=answer_text, kind='prepared_sql', sources=[], provider='system', model='catalog',
                    table=None,
                    meta={**meta, 'status':'done', 'entity':request.entity, 'answer_type':'list',
                          'response_source':'prepared_sql', 'request_id':rid, 'empty_result':True, 'total_count':0})
    if not count:
        if incident_list and full_count is not None:
            footnote = (f'{len(rows)} مورد از {full_count}' if len(rows) < full_count
                        else f'همهٔ {full_count} مورد نمایش داده شد.')
            limit_desc = ' ' + footnote
        else:
            limit_desc = f' (نمایش {len(rows)} از {full_count})' if full_count is not None else (f' (نمایش {len(rows)} مورد اول)' if meta.get('limit_reached') or len(rows) >= limit else '')
            footnote = limit_desc.strip() or f'(نمایش {len(rows)} رکورد)'
        ans_text = ('فهرست مشتریان حقوقی در دامنهٔ مجاز' if request.entity == 'account' else 'فهرست رکوردهای منطبق') + limit_desc + '؛ مرجع از دادهٔ مجاز احراز شد.'
    else:
        ans_text = 'تعداد رکوردهای منطبق: ' + str(rows[0]['total_count'])
    table_dict = dict(columns=columns,rows=rows,**prepared_display(columns,rows,spec,{c:c for c in columns}))
    if not count:
        table_dict['footnote'] = footnote
    return dict(answer=ans_text,
        kind='prepared_sql',sources=[],provider='system',model='catalog',
        table=table_dict,
        meta={**meta,'status':'done','entity':request.entity,'answer_type':request.operation,
              'response_source':'prepared_sql','request_id':rid,'context_projection':{c:c for c in columns},'sort_by':request.sort_by or 'created_desc'})

def semantic_read(p,previous,snapshot,settings,executor,rid,cancel_event=None,*,date_bounds=()):
    """Validated semantic slots -> the existing parameterized tools, no NL reparse."""
    from app.sql_agent.semantic_request import SemanticRequest,Predicate
    entity=p['entity'];spec=snapshot.sources[entity];predicates=[]
    if entity=='account' and p['role']=='customer' and p['name'] and p['requested_field']=='phone' and 'Telephone1' in spec['columns']:
        service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
        identity,details=service._resolve_customer_reference(p['name'],account_only=True,require_created=True)
        if identity is None:
            return dict(answer='مشتری یکتای مجاز پیدا نشد؛ تلفن حدس زده نشد.',kind='clarification',sources=[],provider='system',model='catalog',meta=dict(status='clarify',reason=details.get('resolution','customer_unresolved'),query_executed=False,entity='account')),None
        _,source,_=service._mapping('account');fields=['AccountId','Name','Telephone1']
        rows,meta=service._execute('SELECT TOP 2 [AccountId],[Name],[Telephone1] FROM '+source+' WHERE [AccountId] = ? ORDER BY [AccountId]',[identity[0]],'account',2)
        if len(rows)!=1:raise CatalogConfigError('مرجع مشتری دیگر یکتا نیست.')
        return dict(answer='شماره تلفن ثبت‌شدهٔ همان مشتری حقوقی.' if rows[0].get('Telephone1') else 'برای این مشتری شماره تلفن ثبت نشده است.',kind='prepared_sql',sources=[],provider='system',model='catalog',table=dict(columns=fields,rows=rows,**prepared_display(fields,rows,spec,{c:c for c in fields})),meta={**meta,'status':'done','entity':'account','answer_type':'detail','response_source':'prepared_sql','request_id':rid}),None
    if entity=='incident' and p['role']=='record' and p['name'] and p['requested_field'] in ('identifier','status','description','default'):
        if p['requested_field']=='description':
            return dict(answer='نمایش شرح تیکت بر اساس شماره فعلاً پشتیبانی نمی‌شود.',
                        kind='clarification',sources=[],provider='system',model='catalog',
                        meta=dict(status='unsupported',reason='ticket_description_unavailable',
                                  entity=entity,request_id=rid,query_executed=False)),None
        service=CatalogIncidentSqlService(settings,snapshot,executor,rid,cancel_event=cancel_event)
        fields=[field for field in policy_for(snapshot)['detail_fields'] if field.casefold()!='description']
        rows,meta=service.incident_record(None,fields,ticket_number=p['name'])
        if len(rows)!=1:
            return dict(answer='شمارهٔ تیکت یکتا نیست؛ شمارهٔ دقیق را بررسی کنید.' if rows else 'تیکتی با این شماره در دامنهٔ مجاز پیدا نشد.',kind='clarification',sources=[],provider='system',model='catalog',
                meta={**meta,'status':'clarify','reason':'ticket_number_ambiguous' if rows else 'ticket_not_found','entity':'incident','request_id':rid}),None
        columns=list(rows[0])
        return dict(answer='اطلاعات ثبت‌شدهٔ همان شماره تیکت؛ مرجع از دادهٔ مجاز احراز شد.',kind='prepared_sql',sources=[],provider='system',model='catalog',
            table=dict(columns=columns,rows=rows,**prepared_display(columns,rows,spec,{c:c for c in columns})),
            meta={**meta,'status':'done','entity':'incident','answer_type':'list','response_source':'prepared_sql','request_id':rid,'context_projection':{c:c for c in columns}}),None
    if p['status']!='preserve':
        if p['status']=='open':
            alias=spec.get('semantic',{}).get('status_aliases',{}).get('باز')
            if entity=='incident':
                values=tuple(policy_for(snapshot)['open_values']);observed=resolve(spec,{'open'})
                if set(values)!=set(observed):raise CatalogConfigError('قرارداد باز با metadata همین منبع متفاوت است.')
                alias=dict(column='StateCode',values=values)
            elif entity=='opportunity':
                if 'StateCode' not in spec.get('columns', ()):
                    from app.sql_agent.concept_scope import MISSING_REFERENCE
                    return dict(answer=MISSING_REFERENCE, kind='clarification', sources=[], provider='system',
                                model='catalog', meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                                          query_executed=False, request_id=rid)), None
                alias=dict(column='StateCode',values=(0,))
            if not alias:raise CatalogConfigError('نگاشت باز تأیید نشده است.')
            col=alias['column'];values=tuple(alias['values'])
        else:
            col,raw=p['status'].split(':');values=tuple(int(v) for v in raw.split(','))
        if entity in ('opportunity', 'lead') and col != 'StateCode':
            from app.sql_agent.concept_scope import MISSING_REFERENCE
            return dict(answer='فعلاً پشتیبانی نمی‌شود. '+MISSING_REFERENCE, kind='clarification',
                        sources=[], provider='system', model='catalog',
                        meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                  query_executed=False, request_id=rid)), None
        predicates.append(Predicate(col,'in',values))
    elif p['reference']=='scope':
        predicates.extend(Predicate(x['column'],x['operator'],tuple(x['values'])) for x in previous.get('predicates',()))
    if p['priority']!='preserve':
        if entity!='incident':raise CatalogConfigError('اولویت این منبع پشتیبانی نشده است.')
        values=policy_for(snapshot)['priority_values'];index=('high','normal','low').index(p['priority'])
        predicates.append(Predicate('PriorityCode','in',(values[index],)))
    if p['name'] or p['reference']=='scope':
        if entity in ('opportunity', 'lead'):
            service = CatalogIncidentSqlService(settings, snapshot, executor, rid, cancel_event=cancel_event)
            if p['role'] == 'owner':
                norm_name = str(p['name'] or '').strip()
                stripped = re.sub(r'^(?:خانم|آقای|اقای)\s+', '', norm_name)
                urows, _ = service._execute('SELECT DISTINCT TOP 2 [OwnerId] AS [id], [OwnerIdName] AS [name] FROM dbo.Incident WHERE [OwnerIdName] LIKE ? AND [OwnerId] IS NOT NULL', [f'%{stripped}%'], 'incident', 2)
                if len(urows) == 1:
                    predicates.append(Predicate('OwnerId', '=', (urows[0]['id'],)))
                elif not urows:
                    return dict(answer='مالکی با این نام در سیستم یافت نشد.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'owner_not_found', 'entity':entity, 'request_id':rid}), None
                else:
                    return dict(answer='این نام به چند مالک مربوط است؛ نام کامل را بفرمایید.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'owner_ambiguous', 'entity':entity, 'request_id':rid}), None
            elif p['role'] == 'customer':
                account_type = snapshot.entity_codes.get('account')
                if not {'CustomerId', 'CustomerIdType'} <= set(spec['columns']) or type(account_type) is not int:
                    from app.sql_agent.concept_scope import MISSING_REFERENCE
                    return dict(answer='فعلاً پشتیبانی نمی‌شود. '+MISSING_REFERENCE, kind='clarification',
                                sources=[], provider='system', model='catalog',
                                meta=dict(status='unsupported', reason='reference_scope_unavailable',
                                          query_executed=False, request_id=rid)), None
                match, details = service._lookup_account_name(p['name'])
                if match is None:
                    choices = [entry['name'] for entry in details.get('candidates', ())]
                    return dict(answer='لطفاً نام دقیق مشتری را مشخص کنید.' if choices else 'مشتری یکتا پیدا نشد.',
                                kind='clarification', sources=[], provider='system', model='catalog',
                                meta=dict(status='clarify', reason=details['resolution'], name_options=choices,
                                          query_executed=False, request_id=rid)), None
                predicates.extend((Predicate('CustomerId', '=', (match[0],)),
                                   Predicate('CustomerIdType', '=', (account_type,))))
            elif p['role'] in ('record', 'none') and p['name']:
                title_col = spec.get('semantic', {}).get('name_column') or spec.get('semantic', {}).get('title_column') or 'Name'
                if title_col in spec['columns']:
                    predicates.append(Predicate(title_col, 'like', (f"%{p['name']}%",)))
        elif entity == 'incident':
            if p['role'] == 'record' and p['name']:
                predicates.append(Predicate('Title', 'like', (f"%{p['name']}%",)))
            elif p['role'] == 'owner':
                from app.sql_agent.local_role_read import answer_owner
                if p['reference']=='scope' or p['date_period']!='none' or p['priority']!='preserve':return None,None
                if p['operation'] not in ('count', 'list') or p['status'] not in ('preserve', 'open'):
                    return None, None
                data=answer_owner('',snapshot,settings,executor,rid,cancel_event,resolved_request=dict(
                    role='مالک', name=p['name'], count=p['operation']=='count', open=p['status']=='open',
                    latest=p['limit']==1 and p['sort'] in ('created', 'created_desc')))
                if data is None:
                    return None, None
                data['meta']['entity']='incident'
                return data, data.pop('scope', None)
            else:
                from types import SimpleNamespace
                period_val = p['date_period'] if p.get('date_period', 'none') != 'none' else previous.get('date_period')
                bounds_val = date_bounds or (previous.get('bounds') or previous.get('effective_bounds')
                                             if p['reference']=='scope' else ())
                if not bounds_val and period_val and period_val != 'none':
                    from app.sql_agent.temporal_contract import temporary_incident_bounds
                    bounds_val = temporary_incident_bounds(period_val)
                match = None if p['reference'] == 'scope' else dict(
                    method=('count' if p['operation'] == 'count' else 'list') + '_customer_incidents',
                    name=p['name'], limit=p['limit'] or 10, open_only=p['status'] == 'open',
                    date_period=period_val, bounds=bounds_val
                )
                if p['priority'] != 'preserve' or p['status'] not in ('preserve', 'open'): return None, None
                previous = {**previous, 'typed_followup': dict(operation=p['operation'], status=p['status'], sort=p['sort'])} if p['reference'] == 'scope' else {}
                if p['reference'] == 'scope' and p['limit'] is not None: previous['limit'] = p['limit']
                if bounds_val:
                    previous['bounds'] = bounds_val
                    previous['date_period'] = period_val
                return customer_read('', SimpleNamespace(sql=previous), match, snapshot, settings, executor, rid, cancel_event)
        else:
            return None, None
    bounds=date_bounds or None
    if not bounds and p['date_period']!='none':
        if entity not in ('incident','opportunity','lead') or p['date_period'] not in ('today','yesterday','this_week','last_week','this_month','last_month','this_year','recent_days'):return None,None
        from app.sql_agent.temporal_contract import temporary_incident_bounds
        bounds=temporary_incident_bounds(p['date_period'])
    count=p['operation']=='count'
    sort_val = p.get('sort', 'none')
    order_col = ''
    if not count:
        if sort_val in ('amount_desc', 'amount_asc') or (entity == 'opportunity' and sort_val in ('amount_desc', 'amount_asc')):
            order_col = 'EstimatedValue'
        elif 'CreatedOn' in spec['columns']:
            order_col = 'CreatedOn'
    requested_limit = p['limit'] if entity == 'incident' else p['limit'] or 10
    req=SemanticRequest(entity=entity,operation=p['operation'],predicates=tuple(predicates),limit=None if count else requested_limit,
        order_column=order_col,sort_by=sort_val if not count and sort_val != 'none' else '')
    data=sales_read(req,snapshot,settings,executor,rid,cancel_event,raw_bounds=bounds,semantic_request=True)
    if data is None:return None,None
    scope=dict(entity=entity,operation=req.operation,predicates=[dict(column=x.column,operator=x.operator,values=list(x.values)) for x in req.predicates],
        limit=req.limit,sort_by=p['sort'],created_at=time.time(),catalog_version=snapshot.catalog_version,semantic_version=snapshot.semantic_version)
    if bounds:
        scope['date_period']=p['date_period']
        scope['bounds']=bounds
        data['meta']['effective_range']=dict(start=bounds[0].isoformat(),end=bounds[1].isoformat(),basis='utc_tehran_calendar',timezone='Asia/Tehran',source_timezone_verified=True,source_utc_verified=False)
        data['answer']+='\nبازه بر مبنای ساعت محلی تهران و تبدیل‌شده به UTC روی فیلد CreatedOn است: شروع شامل و پایان خارج.'
    return data,scope
