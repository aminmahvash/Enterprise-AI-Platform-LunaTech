from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8')
anchor="        prepared = get_question_router().match_prepared(question, decision,\n            status_templates=getattr(self._settings,'pilot_incident_status_templates',False),"
pref="""        if owner_scope and getattr(principal,'catalog_questions',False):
            from app.sql_agent.local_role_read import incident_role
            from app.core.text_normalization import original_span
            customer_role=incident_role(question)
            if customer_role and customer_role['role']=='مشتری':
                role_text=original_span(question,*customer_role['role_span'])
                if role_text:question=question.replace(role_text,'شرکت',1)
"""
assert s.count(anchor)==1;s=s.replace(anchor,pref+anchor)
# Refuse legacy state requests for builders which cannot accept a state predicate.
anchor='''        rid = request_id or ""
        has_required_customer_scope = bool('''
new='''        rid = request_id or ""
        from app.sql_agent.incident_states import requested as requested_states
        if (decision.route.value.startswith('INCIDENT_') and decision.route is not QuestionRoute.INCIDENT_CUSTOMER_SQL
                and requested_states(question)):
            return self._followup_clarification('این مسیر predicate وضعیت تیکت را پشتیبانی نمی‌کند؛ درخواست با فیلتر تأییدشده لازم است.','status_predicate_unsupported',session_id,rid)
        has_required_customer_scope = bool('''
assert s.count(anchor)==1;s=s.replace(anchor,new)
# Preserve controlled failure responses for the additional deterministic internal tool.
old='''            data=sales_read(semantic_request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            if data is not None:'''
new='''            try:data=sales_read(semantic_request,snapshot,self._settings,self._sql_agent()._executor,rid,cancel_event)
            except PreparedReadCancelled:return self._cancelled_result(session_id,rid)
            except Exception:
                data=dict(answer='پرس‌وجوی فروش انجام نشد؛ نتیجهٔ خالی یا عدد جایگزین ساخته نشد.',kind='clarification',sources=[],provider='system',model='',meta=dict(status='execution_failed',reason='sales_read_failed',query_executed=False,request_id=rid))
            if data is not None:'''
assert s.count(old)==1;s=s.replace(old,new)
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/services/question_router.py';s=p.read_text(encoding='utf-8');start=s.index('    def _match_incident_company');end=s.index('    def match_prepared',start);block=s[start:end]
block=block.replace('(?P<state>باز|فعال)', '(?P<state>باز|فعال|بسته|لغو|لغوشده)')
old="account_only=True,open_only=bool(match.groupdict().get('state')))"
new="account_only=True,open_only=match.groupdict().get('state') in ('باز','فعال'),\n                        **({'state_intent':'closed' if match.group('state')=='بسته' else 'cancelled'} if match.groupdict().get('state') in ('بسته','لغو','لغوشده') else {}))"
assert block.count(old)==1;block=block.replace(old,new);s=s[:start]+block+s[end:];p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/sql_agent/owner_tools.py';s=p.read_text(encoding='utf-8');s=s.replace("        if match.get('open_only'):intents.add('open')", "        intents={match['state_intent']} if match.get('state_intent') else {'open'} if match.get('open_only') else set()")
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/sql_agent/executor.py';s=p.read_text(encoding='utf-8')
for name in ('count_customer_incidents','list_customer_incidents'):
 start=s.index('    def '+name+'(');end=s.index('\n    def ',start+5);b=s[start:end]
 b=b.replace('open_only=False):','open_only=False, state_intent=None):').replace('open_only=False, limit=10):','open_only=False, limit=10, state_intent=None):')
 b=b.replace("        state = incident_open_code(self._snapshot) if open_only else None", "        from app.sql_agent.incident_states import resolve\n        state=resolve(self._snapshot.sources['incident'],{state_intent})[0] if state_intent else incident_open_code(self._snapshot) if open_only else None")
 b=b.replace("if open_only else ''", "if state is not None else ''").replace("[state] if open_only else []", "[state] if state is not None else []")
 s=s[:start]+b+s[end:]
p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8');anchor="                if match['method']=='list_customer_incidents':options['limit']=match['limit']";assert anchor in s;s=s.replace(anchor,anchor+"\n                if match.get('state_intent'):options['state_intent']=match['state_intent']");p.write_text(s,encoding='utf-8',newline='\n')
