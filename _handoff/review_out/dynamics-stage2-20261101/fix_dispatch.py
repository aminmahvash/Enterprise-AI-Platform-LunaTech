from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8')
start=s.index("        if owner_scope and getattr(principal,'catalog_questions',False) and date_filter in (None,'','all') and time_filter is None:")
end=s.index('        semantic_request = parse_request',start)
block=s[start:end]
s=s[:start]+s[end:]
anchor="        if owner_scope and getattr(principal,'catalog_questions',False):\n            from app.sql_agent.local_role_read import incident_role,answer_owner"
assert s.count(anchor)==1
preface="""        prepared = get_question_router().match_prepared(question, decision,
            status_templates=getattr(self._settings,'pilot_incident_status_templates',False),
            account_customer=any(r['name']=='incident_customer_account' for r in snapshot.relationships),owner_open=owner_scope)
"""
s=s.replace(anchor,preface+block+anchor)
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/sql_agent/semantic_request.py';s=p.read_text(encoding='utf-8');anchor='    tail = q\n';assert s.count(anchor)==1
s=s.replace(anchor,anchor+"    if key=='opportunity':\n        tail=re.sub(r'(?<!\\w)فرصت(?:\\s*(?:ها|های))?\\s+فروش(?!\\w)',' ',tail)\n")
p.write_text(s,encoding='utf-8',newline='\n')
