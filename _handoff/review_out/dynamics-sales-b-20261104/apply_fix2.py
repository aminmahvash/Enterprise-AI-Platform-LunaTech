import pathlib

ROOT = pathlib.Path(r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app")

# 1. semantic_request.py: add 'like' support to implies()
sr_path = ROOT / "sql_agent" / "semantic_request.py"
sr_text = sr_path.read_text(encoding="utf-8")

old_like = """        if p.operator=='prefix':
            return (isinstance(node,exp.Like) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0]+'%'
                and (p.values[0].isascii() or isinstance(node.expression,exp.National)))"""

new_like = """        if p.operator in ('like', 'contains'):
            return (isinstance(node,exp.Like) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0])
        if p.operator=='prefix':
            return (isinstance(node,exp.Like) and column(node.this,p.column)
                and isinstance(node.expression,(exp.Literal,exp.National))
                and node.expression.this==p.values[0]+'%'
                and (p.values[0].isascii() or isinstance(node.expression,exp.National)))"""

assert old_like in sr_text, "old_like not found"
sr_text = sr_text.replace(old_like, new_like, 1)
sr_path.write_text(sr_text, encoding="utf-8")
print("1. semantic_request.py implies() updated.")

# 2. owner_tools.py: customer role fallback to owner when not in Account
ot_path = ROOT / "sql_agent" / "owner_tools.py"
ot_text = ot_path.read_text(encoding="utf-8")

old_cust = """            elif p['role'] == 'customer':
                norm_name = str(p['name'] or '').strip()
                stripped = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
                arows, _ = service._execute('SELECT TOP 2 [AccountId] AS [id], [Name] AS [name] FROM dbo.Account WHERE [Name] LIKE ?', [f'%{stripped}%'], 'account', 2)
                if len(arows) == 1:
                    predicates.append(Predicate('CustomerId', '=', (arows[0]['id'],)))
                elif 'CustomerIdName' in spec['columns']:
                    predicates.append(Predicate('CustomerIdName', 'like', (f"%{stripped}%",)))
                else:
                    urows, _ = service._execute('SELECT DISTINCT TOP 2 [OwnerId] AS [id], [OwnerIdName] AS [name] FROM dbo.Incident WHERE [OwnerIdName] LIKE ? AND [OwnerId] IS NOT NULL', [f'%{stripped}%'], 'incident', 2)
                    if len(urows) == 1:
                        predicates.append(Predicate('OwnerId', '=', (urows[0]['id'],)))
                    elif not arows and not urows:
                        return dict(answer='مشتری یا مالکی با این نام یافت نشد.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_not_found', 'entity':entity, 'request_id':rid}), None
                    else:
                        return dict(answer='این نام به چند مشتری یا مالک مربوط است؛ نام کامل را بفرمایید.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_ambiguous', 'entity':entity, 'request_id':rid}), None"""

new_cust = """            elif p['role'] == 'customer':
                norm_name = str(p['name'] or '').strip()
                stripped = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\s+', '', norm_name).strip()
                arows, _ = service._execute('SELECT TOP 2 [AccountId] AS [id], [Name] AS [name] FROM dbo.Account WHERE [Name] LIKE ?', [f'%{stripped}%'], 'account', 2)
                if len(arows) == 1:
                    predicates.append(Predicate('CustomerId', '=', (arows[0]['id'],)))
                else:
                    urows, _ = service._execute('SELECT DISTINCT TOP 2 [OwnerId] AS [id], [OwnerIdName] AS [name] FROM dbo.Incident WHERE [OwnerIdName] LIKE ? AND [OwnerId] IS NOT NULL', [f'%{stripped}%'], 'incident', 2)
                    if len(urows) == 1:
                        predicates.append(Predicate('OwnerId', '=', (urows[0]['id'],)))
                    elif 'CustomerIdName' in spec['columns'] and arows:
                        predicates.append(Predicate('CustomerIdName', 'like', (f"%{stripped}%",)))
                    elif not arows and not urows:
                        return dict(answer='مشتری یا مالکی با این نام یافت نشد.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_not_found', 'entity':entity, 'request_id':rid}), None
                    else:
                        return dict(answer='این نام به چند مشتری یا مالک مربوط است؛ نام کامل را بفرمایید.', kind='clarification', sources=[], provider='system', model='catalog', meta={'status':'clarify', 'reason':'customer_ambiguous', 'entity':entity, 'request_id':rid}), None"""

assert old_cust in ot_text, "old_cust not found"
ot_text = ot_text.replace(old_cust, new_cust, 1)
ot_path.write_text(ot_text, encoding="utf-8")
print("2. owner_tools.py updated.")

# 3. conversational_agent.py: instruct SYSTEM on person names for opportunity/lead
ca_path = ROOT / "sql_agent" / "conversational_agent.py"
ca_text = ca_path.read_text(encoding="utf-8")

old_sys = 'For oldest/first ticket or record: use sort=created_asc, limit=limit:1.'
new_sys = 'For person names with opportunities or leads (sales rep/internal owner), use role=owner. For company/customer names, use role=customer. For oldest/first ticket or record: use sort=created_asc, limit=limit:1.'

assert old_sys in ca_text, "old_sys not found"
ca_text = ca_text.replace(old_sys, new_sys, 1)
ca_path.write_text(ca_text, encoding="utf-8")
print("3. conversational_agent.py SYSTEM prompt updated.")

print("ALL FIXES APPLIED SUCCESSFULLY!")
