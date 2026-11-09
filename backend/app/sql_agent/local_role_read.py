"""Bounded same-source owner and customer display-name reads; no invented CRM relationship."""
import re
import time
from app.core.text_normalization import normalize_text, original_span
from app.sql_agent.executor import CatalogIncidentSqlService
from app.sql_agent.formatter import prepared_display
from app.sql_agent.incident_natural import policy_for


def norm_compact(s):
    if not s:
        return ''
    s = str(s).translate(str.maketrans('يىك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩\\', 'ییک01234567890123456789پ'))
    s = re.sub(r'^(?:شرکت|موسسه|مؤسسه|کارخانه|فروشگاه|سازمان|گروه|صنایع|خانم|آقای|اقای)\s+', '', s.strip())
    s = re.sub(r'[\s\u200c\-_«»"\'\.,،؛;:!?؟]', '', s)
    return s.lower()


def incident_role(question):
    q = normalize_text(question).strip(' ؟?!.،,')
    q_mapped = q.translate(str.maketrans('\\', 'پ'))
    
    # Check count prefixes & suffixes
    count_prefix_pat = r'^(?:تعداد|شمارش|چندتا|چند تا|چنتا|چند)\s+'
    count_suffix_pat = r'(?:\s+(?:چند\s*تاست|چند\s*تا\s*است|چندتاست|چندتا\s*است|چقدر\s*است|چند\s*(?:تا\s*)?تیکت\s*(?:زده|داره|ثبت\s*کرده)|چندتا\s*تیکت\s*(?:زده|داره)|چند\s*مورد\s*است))(?:\s+(?:داریم|هست))?$'
    
    is_count = False
    m_cp = re.search(count_prefix_pat, q_mapped)
    if m_cp:
        is_count = True
        q_clean = q_mapped[m_cp.end():].strip()
    else:
        q_clean = q_mapped

    m_cs = re.search(count_suffix_pat, q_clean)
    if m_cs:
        is_count = True
        q_clean = q_clean[:m_cs.start()].strip()

    # Check latest signals
    latest = False
    latest_pat = r'(?:^|\s+)(?:آخرین|اخرین|جدیدترین|آخر|اخر|تازه‌ترین|تازه ترین)(?:\s+|$)'
    m_lat = re.search(latest_pat, q_clean)
    if m_lat:
        latest = True
        q_clean = (q_clean[:m_lat.start()] + ' ' + q_clean[m_lat.end():]).strip()

    # Strip action endings
    action_pat = r'(?:\s+(?:(?:را|رو)\s+)?(?:نشان\s*بده|نشون\s*بده|نمایش\s*بده|بشمار|بگو|داریم|چی\s*بوده|چی\s*بود|چیست|چیه))+$'
    q_clean = re.sub(action_pat, '', q_clean).strip()

    ent_pat = r'(?:فهرست\s+)?(?:تیکت|کیس|incident)(?:\s*(?:های|ها))?'
    m_ent = re.search(ent_pat, q_clean)
    
    state_open = bool(re.search(r'\b(?:باز|فعال)\b', q_clean))
    q_clean = re.sub(r'\b(?:باز|فعال)\b', '', q_clean).strip()
    
    role = None
    role_span = None
    m_role = re.search(r'\b(مالک|مسئول|مشتری|شرکت)\b', q_clean)
    if m_role:
        role = m_role.group(1)
        role_span = m_role.span(1)
        q_clean = (q_clean[:m_role.start()] + ' ' + q_clean[m_role.end():]).strip()
        
    if m_ent:
        q_clean = re.sub(ent_pat, '', q_clean).strip()
        
    q_clean = re.sub(r'^(?:های|ها|از|برای)\s+', '', q_clean).strip()
    q_clean = re.sub(r'\s+(?:های|ها|رو|را)$', '', q_clean).strip()
    raw_name = q_clean.strip(' «»"\'')
    
    # Reject noise words
    if set(raw_name.split()) & set('به تفکیک براساس بر اساس با که بدون در از تا دارای وضعیت اولویت امروز دیروز هفته ماه سال باز فعال بسته کل همه شرح'.split()):
        return None
        
    name = raw_name.strip()
    if not name or len(name) < 2 or len(name) > 200 or any(ord(c) < 32 for c in name):
        return None
        
    return dict(role=role, name=name, count=is_count, latest=latest, open=state_open, role_span=role_span)


def find_owner_candidates(name, service, source, max_rows):
    """Search for owner candidates in dbo.Incident.OwnerIdName."""
    names = [name]
    stripped = re.sub(r'^(?:خانم|آقای|اقای)\s+', '', name)
    if stripped != name:
        names.append(stripped)
    owners, _ = service._execute(
        'SELECT DISTINCT TOP 3 [OwnerId] AS [owner_id], [OwnerIdName] AS [name] FROM ' + source +
        ' WHERE [OwnerIdName] IN (' + ','.join('?' for _ in names) + ') AND [OwnerId] IS NOT NULL ORDER BY [OwnerId]',
        names, 'incident', 3
    )
    from app.services.incident_sql import normalize_canonical_guid
    candidates = []
    for r in owners:
        oid = normalize_canonical_guid(r.get('owner_id'))
        if oid and r.get('name') and not any(c['id'] == oid for c in candidates):
            candidates.append(dict(id=oid, name=r['name'], role='مالک'))
    if not candidates and (stripped != name or len(name.split()) == 1):
        escaped = ''.join('\\' + c if c in '\\%_[' else c for c in stripped)
        rows, _ = service._execute(
            'SELECT DISTINCT TOP 3 [OwnerId] AS [owner_id], [OwnerIdName] AS [name] FROM ' + source +
            " WHERE [OwnerId] IS NOT NULL AND ([OwnerIdName] = ? OR [OwnerIdName] LIKE ? ESCAPE '\\') ORDER BY [OwnerIdName]",
            [stripped, '% ' + escaped], 'incident', min(3, max_rows)
        )
        for r in rows:
            oid = normalize_canonical_guid(r.get('owner_id'))
            if oid and r.get('name') and not any(c['id'] == oid for c in candidates):
                candidates.append(dict(id=oid, name=r['name'], role='مالک'))
    return candidates


def find_customer_candidates(name, service):
    """Search for customer candidates in dbo.Account via service._resolve_customer_reference."""
    resolved, details = service._resolve_customer_reference(name, account_only=True, require_created=True)
    if resolved is not None:
        cid, ctype, cname = resolved
        return [dict(id=str(cid), name=cname, role='مشتری', type=ctype)]
    candidates = []
    for c in details.get('candidates', []):
        cid = c.get('account_id') or c.get('id')
        if cid and c.get('name'):
            candidates.append(dict(id=str(cid), name=c['name'], role='مشتری', type=1))
    return candidates


def execute_owner_query(owner, scope, service, snapshot, settings):
    """Execute parameterized query for a verified owner."""
    from app.services.incident_sql import normalize_canonical_guid
    from app.sql_agent.pilot_contracts import incident_open_code
    spec = snapshot.sources.get('incident', {})
    _, source, _ = service._mapping('incident')
    qi = service._qi
    oid = normalize_canonical_guid(owner['id'])
    params = [oid]
    where = ' WHERE [OwnerId] = ?'
    if scope.get('open'):
        where += ' AND [StateCode] = ?'
        params.append(incident_open_code(snapshot))
    count = scope.get('count', False)
    latest = scope.get('latest', False)
    limit = 1 if (count or latest) else min(10, settings.sql_agent_max_rows)
    columns = ['total_count'] if count else [c for c in ('IncidentId','TicketNumber','Title','OwnerIdName','StateCode','StatusCode') if c in spec['columns']]
    select = 'COUNT_BIG([IncidentId]) AS [total_count]' if count else 'TOP ' + str(limit) + ' ' + ', '.join(qi(c) for c in columns)
    sql = 'SELECT ' + select + ' FROM ' + source + where + ('' if count else ' ORDER BY [CreatedOn] DESC, [IncidentId] DESC')
    rows, details = service._execute(sql, params, 'incident', 1 if count else limit)
    if count and not (len(rows) == 1 and type(rows[0].get('total_count')) is int and rows[0]['total_count'] >= 0):
        raise ValueError('INVALID_OWNER_COUNT')
    owner_name = owner.get('name', '')
    if count:
        answer = f"تعداد تیکت‌های مالک {owner_name}: {rows[0]['total_count']}"
    elif latest:
        answer = f"آخرین تیکت ثبت‌شدهٔ مالک {owner_name}؛ {len(rows)} رکورد نمایش داده شد."
    else:
        answer = f"تیکت‌های مالک {owner_name}: {len(rows)} رکورد نمایش داده شد."
    import time
    scope_sql = dict(
        question=scope.get('question', ''), entity='incident',
        operation='count' if count else ('latest' if latest else 'list'),
        bound_owner=dict(id=owner['id'], name=owner_name),
        limit=limit, sort_by='created_desc', created_at=time.time(),
        catalog_version=snapshot.catalog_version, semantic_version=snapshot.semantic_version,
        filters=[f"مالک {owner_name}"] + (['وضعیت باز'] if scope.get('open') else [])
    )
    return dict(
        answer=answer, kind='prepared_sql', sources=[], provider='system', model='template',
        table=dict(columns=columns, rows=rows, **prepared_display(columns, rows, spec, {c: c for c in columns})),
        meta={**details, 'status': 'done', 'intent': 'DATA', 'llm_calls': 0, 'data_reads': 2,
              'sql_agent_invoked': False, 'answer_type': 'count' if count else ('latest' if latest else 'list'),
              'template_id': 'INCIDENT_OWNER_NAME_SQL', 'response_source': 'prepared_sql',
              'entity': 'incident', 'role': 'مالک', 'resolved_name': owner_name,
              'context_projection': {c: c for c in columns}, 'sort_by': 'created_desc'},
        scope=scope_sql
    )


def execute_customer_query(customer, scope, service, snapshot, settings):
    """Execute parameterized query for a verified customer."""
    from app.services.incident_sql import normalize_canonical_guid
    from app.sql_agent.pilot_contracts import incident_open_code
    spec = snapshot.sources.get('incident', {})
    policy = policy_for(snapshot)
    fields = list(policy['list_fields'])
    for field in ('IncidentId', 'CustomerId', 'CustomerIdType'):
        if field not in spec['columns']:
            raise ValueError('ستون لازم برای دامنهٔ مشتری فعال نیست.')
    _, source, _ = service._mapping('incident')
    cid = normalize_canonical_guid(customer['id'])
    ctype = customer.get('type', 1)
    params = [cid, ctype]
    where = ' WHERE [CustomerId] = ? AND [CustomerIdType] = ?'
    if scope.get('open'):
        where += ' AND [StateCode] = ?'
        params.append(incident_open_code(snapshot))
    count = scope.get('count', False)
    latest = scope.get('latest', False)
    limit = 1 if (count or latest) else min(10, settings.sql_agent_max_rows)
    columns = ['total_count'] if count else fields
    select = 'COUNT_BIG([IncidentId]) AS [total_count]' if count else 'TOP ' + str(limit) + ' ' + ', '.join(service._qi(c) for c in fields)
    sql = 'SELECT ' + select + ' FROM ' + source + where + ('' if count else ' ORDER BY [CreatedOn] DESC, [IncidentId] DESC')
    rows, details = service._execute(sql, params, 'incident', 1 if count else limit)
    if count and not (len(rows) == 1 and type(rows[0].get('total_count')) is int and rows[0]['total_count'] >= 0):
        raise ValueError('INVALID_CUSTOMER_COUNT')
    cust_name = customer.get('name', '')
    if count:
        answer = f"تعداد تیکت‌های مشتری {cust_name}: {rows[0]['total_count']}"
    elif latest:
        answer = f"آخرین تیکت ثبت‌شدهٔ مشتری {cust_name}؛ {len(rows)} رکورد نمایش داده شد."
    else:
        answer = f"فهرست تیکت‌های مشتری {cust_name}؛ {len(rows)} رکورد نمایش داده شد."
    return dict(
        answer=answer, kind='prepared_sql', sources=[], provider='system', model='template',
        table=dict(columns=columns, rows=rows, **prepared_display(columns, rows, spec, {c: c for c in columns})),
        meta={**details, 'status': 'done', 'intent': 'DATA', 'llm_calls': 0, 'data_reads': 2,
              'sql_agent_invoked': False, 'answer_type': 'count' if count else ('latest' if latest else 'list'),
              'template_id': 'INCIDENT_CUSTOMER_NAME_SQL', 'response_source': 'prepared_sql',
              'entity': 'incident', 'role': 'مشتری', 'resolved_name': cust_name}
    )


def answer_incident_role(question, snapshot, settings, executor, rid, cancel_event=None, *, resolved_request=None):
    scope = resolved_request if resolved_request is not None else incident_role(question)
    if not scope:
        return None
    spec = snapshot.sources.get('incident', {})
    if not {'OwnerId', 'OwnerIdName', 'IncidentId'} <= set(spec.get('columns', ())):
        return None
    service = CatalogIncidentSqlService(settings, snapshot, executor, rid, cancel_event=cancel_event)
    _, source, _ = service._mapping('incident')
    max_rows = getattr(settings, 'sql_agent_max_rows', 10)

    # 1. Explicit Role:
    if scope.get('role') in ('مالک', 'مسئول'):
        owners = find_owner_candidates(scope['name'], service, source, max_rows)
        if len(owners) == 1:
            return execute_owner_query(owners[0], scope, service, snapshot, settings)
        elif len(owners) > 1:
            opts = [o['name'] for o in owners]
            msg = 'این نام به چند مالک ثبت‌شده مربوط است؛ لطفاً مشخص کنید:\n' + '\n'.join(f'{i+1}. مالک: {n}' for i, n in enumerate(opts[:5]))
            return dict(answer=msg, kind='clarification', sources=[], provider='system', model='',
                meta={'status': 'clarify', 'reason': 'owner_ambiguous', 'name_options': opts, 'candidates': owners, 'llm_calls': 0, 'data_reads': 1, 'sql_agent_invoked': False})
        else:
            return dict(answer='مالک با این نام پیدا نشد؛ نام کامل ثبت‌شدهٔ مالک را وارد کنید.', kind='clarification', sources=[], provider='system', model='',
                meta={'status': 'clarify', 'reason': 'owner_not_found', 'llm_calls': 0, 'data_reads': 1, 'sql_agent_invoked': False})

    if scope.get('role') in ('مشتری', 'شرکت'):
        customers = find_customer_candidates(scope['name'], service)
        if len(customers) == 1:
            return execute_customer_query(customers[0], scope, service, snapshot, settings)
        elif len(customers) > 1:
            opts = [c['name'] for c in customers]
            msg = 'چند مشتری با این نام یافت شد؛ لطفاً مشخص کنید:\n' + '\n'.join(f'{i+1}. مشتری: {n}' for i, n in enumerate(opts[:5]))
            return dict(answer=msg, kind='clarification', sources=[], provider='system', model='',
                meta={'status': 'clarify', 'reason': 'customer_ambiguous', 'name_options': opts, 'candidates': customers, 'llm_calls': 0, 'data_reads': 1, 'sql_agent_invoked': False})
        else:
            return dict(answer='مشتری یکتای مجاز پیدا نشد؛ نام کامل مشتری را مشخص کنید.', kind='clarification', sources=[], provider='system', model='',
                meta={'status': 'clarify', 'reason': 'customer_not_found', 'llm_calls': 0, 'data_reads': 1, 'sql_agent_invoked': False})

    # 2. Implicit / Non-explicit Role:
    owners = find_owner_candidates(scope['name'], service, source, max_rows)
    customers = find_customer_candidates(scope['name'], service)

    if len(owners) == 1 and len(customers) == 0:
        return execute_owner_query(owners[0], scope, service, snapshot, settings)
    if len(owners) == 0 and len(customers) == 1:
        return execute_customer_query(customers[0], scope, service, snapshot, settings)

    all_cands = owners + customers
    if len(all_cands) > 1:
        if owners and customers:
            msg = ('این نام هم به عنوان مالک و هم به عنوان مشتری ثبت شده است؛ لطفاً نقش یا گزینهٔ دقیق را مشخص کنید:\n' +
                   '\n'.join(f"{i+1}. {c['role']}: {c['name']}" for i, c in enumerate(all_cands[:5])))
        else:
            role_label = 'مالک' if owners else 'مشتری'
            msg = (f'این نام به چند {role_label} ثبت‌شده مربوط است؛ لطفاً مشخص کنید:\n' +
                   '\n'.join(f"{i+1}. {c['role']}: {c['name']}" for i, c in enumerate(all_cands[:5])))
        opts = [c['name'] for c in all_cands]
        return dict(answer=msg, kind='clarification', sources=[], provider='system', model='',
            meta={'status': 'clarify', 'reason': 'role_ambiguous', 'name_options': opts, 'candidates': all_cands,
                  'llm_calls': 0, 'data_reads': 2, 'sql_agent_invoked': False})

    return dict(answer='مشتری یا مالکی با این نام یافت نشد؛ نام کامل ثبت‌شده را وارد کنید.', kind='clarification', sources=[], provider='system', model='',
        meta={'status': 'clarify', 'reason': 'entity_not_found', 'llm_calls': 0, 'data_reads': 2, 'sql_agent_invoked': False})


def answer_owner(question, snapshot, settings, executor, rid, cancel_event=None, *, resolved_request=None):
    return answer_incident_role(question, snapshot, settings, executor, rid, cancel_event=cancel_event, resolved_request=resolved_request)
