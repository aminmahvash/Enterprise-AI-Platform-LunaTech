import pathlib

ROOT = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app")

# 1. semantic_request.py
sr_path = ROOT / "sql_agent" / "semantic_request.py"
sr_text = sr_path.read_text(encoding="utf-8")

old_sr = """    if request.order_column and not scalar:
        order=tree.args.get('order')
        first=order.expressions[0] if order and order.expressions else None
        if first is None or not column(first.this,request.order_column) or not first.args.get('desc'):
            reject()
    if request.sort_by:
        from app.sql_agent.incident_natural import order_sql,policy_for
        expected=parse_one('SELECT 1 ORDER BY '+order_sql(request,policy_for(snapshot)),read='tsql').args['order']
        if not tree.args.get('order') or tree.args['order'].sql(normalize=True)!=expected.sql(normalize=True):reject()"""

new_sr = """    if request.order_column and not scalar:
        order=tree.args.get('order')
        first=order.expressions[0] if order and order.expressions else None
        desc_expected = False if getattr(request, 'sort_by', '') in ('created_asc', 'oldest', 'amount_asc', 'asc') else True
        if first is None or not column(first.this,request.order_column) or bool(first.args.get('desc')) != desc_expected:
            reject()
    if request.sort_by and request.entity == 'incident':
        from app.sql_agent.incident_natural import order_sql,policy_for
        expected=parse_one('SELECT 1 ORDER BY '+order_sql(request,policy_for(snapshot)),read='tsql').args['order']
        if not tree.args.get('order') or tree.args['order'].sql(normalize=True)!=expected.sql(normalize=True):reject()"""

assert old_sr in sr_text, "semantic_request target not found"
sr_text = sr_text.replace(old_sr, new_sr, 1)
sr_path.write_text(sr_text, encoding="utf-8")
print("1. semantic_request.py patched.")

# 2. owner_tools.py
ot_path = ROOT / "sql_agent" / "owner_tools.py"
ot_text = ot_path.read_text(encoding="utf-8")

# Fix AST proof placeholder binding in sales_read
old_bind = """    values=iter(params)
    def bind(n):
        if not isinstance(n,exp.Placeholder):return n
        value=next(values)
        return exp.Literal.string(value.isoformat()) if hasattr(value,'isoformat') else exp.Literal.number(value)
    proof=parse_one(sql,read='tsql').transform(bind)"""

new_bind = """    def _fmt_lit(v):
        if hasattr(v, 'isoformat'): return f"'{v.isoformat()}'"
        elif isinstance(v, (int, float)): return str(v)
        elif isinstance(v, str): return "'" + v.replace("'", "''") + "'"
        return f"'{v}'"
    concrete_sql = sql
    for _p in params: concrete_sql = concrete_sql.replace('?', _fmt_lit(_p), 1)
    proof = parse_one(concrete_sql, read='tsql')"""

assert old_bind in ot_text, "owner_tools bind target not found"
ot_text = ot_text.replace(old_bind, new_bind, 1)

# Fix role handling and customer_read scoping in semantic_read
old_roles = """            elif p['role'] == 'customer':
                norm_name = str(p['name'] or '').strip()
                stripped = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
                arows, _ = service._execute('SELECT TOP 2 [AccountId] AS [id], [Name] AS [name] FROM dbo.Account WHERE [Name] LIKE ?', [f'%{stripped}%'], 'account', 2)
                if len(arows) == 1:
                    predicates.append(Predicate('CustomerId', '=', (arows[0]['id'],)))
                elif 'CustomerIdName' in spec['columns']:
                    predicates.append(Predicate('CustomerIdName', 'like', (f"%{stripped}%",)))
                else:
                    return dict(answer='مشتری با این نام پیدا نشد.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_not_found', 'entity':entity, 'request_id':rid}), None
            elif p['role'] in ('record', 'none') and p['name']:
                title_col = spec.get('semantic', {}).get('name_column') or spec.get('semantic', {}).get('title_column') or 'Name'
                if title_col in spec['columns']:
                    predicates.append(Predicate(title_col, 'like', (f"%{p['name']}%",)))
        elif entity == 'incident':
            if p['role'] == 'record' and p['name']:
                # Keyword search like لایسنس
                predicates.append(Predicate('Title', 'like', (f"%{p['name']}%",)))
            elif p['role'] == 'owner':
                from app.sql_agent.local_role_read import answer_owner
                if p['reference']=='scope' or p['date_period']!='none' or p['priority']!='preserve':return None,None
                data=answer_owner('',snapshot,settings,executor,rid,cancel_event,resolved_request=dict(role='مالک',name=p['name'],count=p['operation']=='count',open=p['status']=='open'))
                if data is not None:data['meta']['entity']='incident'
                return data,None
        else:
            return None, None
        from types import SimpleNamespace
        period_val = p['date_period'] if p.get('date_period', 'none') != 'none' else previous.get('date_period')
        bounds_val = previous.get('bounds') or previous.get('effective_bounds')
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
        return customer_read('', SimpleNamespace(sql=previous), match, snapshot, settings, executor, rid, cancel_event)"""

new_roles = """            elif p['role'] == 'customer':
                norm_name = str(p['name'] or '').strip()
                stripped = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
                arows, _ = service._execute('SELECT TOP 2 [AccountId] AS [id], [Name] AS [name] FROM dbo.Account WHERE [Name] LIKE ?', [f'%{stripped}%'], 'account', 2)
                if len(arows) == 1:
                    predicates.append(Predicate('CustomerId', '=', (arows[0]['id'],)))
                elif 'CustomerIdName' in spec['columns']:
                    predicates.append(Predicate('CustomerIdName', 'like', (f"%{stripped}%",)))
                else:
                    urows, _ = service._execute('SELECT TOP 2 [SystemUserId] AS [id], [FullName] AS [name] FROM dbo.SystemUser WHERE [FullName] LIKE ? AND [IsDisabled] = 0', [f'%{stripped}%'], 'systemuser', 2)
                    if len(urows) == 1:
                        predicates.append(Predicate('OwnerId', '=', (urows[0]['id'],)))
                    elif not arows and not urows:
                        return dict(answer='مشتری یا مالکی با این نام یافت نشد.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_not_found', 'entity':entity, 'request_id':rid}), None
                    else:
                        return dict(answer='این نام به چند مشتری یا مالک مربوط است؛ نام کامل را بفرمایید.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_ambiguous', 'entity':entity, 'request_id':rid}), None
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
                data=answer_owner('',snapshot,settings,executor,rid,cancel_event,resolved_request=dict(role='مالک',name=p['name'],count=p['operation']=='count',open=p['status']=='open'))
                if data is not None:data['meta']['entity']='incident'
                return data,None
            else:
                from types import SimpleNamespace
                period_val = p['date_period'] if p.get('date_period', 'none') != 'none' else previous.get('date_period')
                bounds_val = previous.get('bounds') or previous.get('effective_bounds')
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
            return None, None"""

assert old_roles in ot_text, "owner_tools roles target not found"
ot_text = ot_text.replace(old_roles, new_roles, 1)
ot_path.write_text(ot_text, encoding="utf-8")
print("2. owner_tools.py patched.")

# 3. conversational_agent.py (allow dynamic enums for mode/sort/etc.)
ca_path = ROOT / "sql_agent" / "conversational_agent.py"
ca_text = ca_path.read_text(encoding="utf-8")

old_ca = """    if modern:
        choices['status']=tuple(response_schema(request)['schema']['properties']['status']['enum'])
        choices['operation']=tuple(response_schema(request)['schema']['properties']['operation']['enum'])"""

new_ca = """    if modern:
        for _p in ('status', 'operation', 'mode', 'sort', 'route', 'priority'):
            if _p in response_schema(request)['schema']['properties']:
                choices[_p] = tuple(response_schema(request)['schema']['properties'][_p]['enum'])"""

assert old_ca in ca_text, "conversational_agent target not found"
ca_text = ca_text.replace(old_ca, new_ca, 1)
ca_path.write_text(ca_text, encoding="utf-8")
print("3. conversational_agent.py patched.")

# 4. chat_service.py (allow unpursued, subject_rank in sales contract field whitelist)
cs_path = ROOT / "services" / "chat_service.py"
cs_text = cs_path.read_text(encoding="utf-8")

old_cs = "sales_contract and p['requested_field'] in ('related','sales_documents','amount','notes','emails','calls','responses')"
new_cs = "sales_contract and p['requested_field'] in ('related','sales_documents','amount','notes','emails','calls','responses','unpursued','subject_rank')"

assert old_cs in cs_text, "chat_service target not found"
cs_text = cs_text.replace(old_cs, new_cs, 1)
cs_path.write_text(cs_text, encoding="utf-8")
print("4. chat_service.py patched.")

print("ALL PATCHES APPLIED SUCCESSFULLY!")
