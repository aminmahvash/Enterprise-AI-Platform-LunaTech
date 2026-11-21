"""Synthetic delegate migration for the expanded existing JSON contract.

This is not an LLM accuracy test; endpoint/tool assertions remain in callers.
"""
def proposal_for(doc,snapshot,explicit=None):
    import re
    from app.sql_agent.semantic_request import parse_request
    from app.sql_agent.local_role_read import incident_role
    from app.services.question_router import QuestionRouter
    from app.sql_agent.incident_natural import ordinal
    from app.core.text_normalization import normalize_question_spelling
    q=normalize_question_spelling(doc.get('current_question',''));parsed=parse_request(q,snapshot);state=doc['state'];context=doc['request']['context']
    p=dict(route='SQL',entity=parsed.entity or context['entity'] or 'incident',operation=parsed.operation or 'list',status='preserve',priority='preserve',sort='none',reference='none',mode='detail',limit='preserve',relationships=[],
        name='',role='none',topic_action='continue',clarification='none',requested_field='default',date_period='none')
    if parsed.limit:p['limit']='limit:'+str(parsed.limit)
    if parsed.order_column:p['sort']='created'
    for predicate in parsed.predicates:
        if predicate.column in ('StateCode','StatusCode') and predicate.operator=='in':p['status']=predicate.column+':'+','.join(str(v) for v in sorted(predicate.values))
    from app.sql_agent.language_interpreter import contract
    kinds={t['kind'] for t in contract(q,snapshot).document()['tokens']}
    if 'open' in kinds:p['status']='open'
    if 'count' in kinds:p['operation']='count'
    n=ordinal(q)
    if n is not None and n>=0:p['reference']='row:'+str(n+1)
    elif state['has_current'] and kinds&{'advice','current','summary'}:p['reference']='current'
    if 'advice' in kinds:p['mode']='advice'
    elif 'summary' in kinds:p['mode']='summary'
    if 'سلام'==q.strip(' !؟?'):p.update(route='GENERAL_CHAT',entity='')
    role=incident_role(q);match=QuestionRouter._match_incident_company(q)
    if match:p.update(entity='incident',name=match['name'],role='customer')
    elif role and role['role'] in ('مالک','مسئول'):p.update(name=role['name'],role='owner')
    elif parsed.slot=='role':
        from test_stage2_owner_tools import NAME
        if NAME in q:p.update(route='CLARIFY',clarification='role',name=NAME)
    if q.strip(' ؟?') in ('مشتری','مالک','نام رکورد') and state.get('pending',{}).get('slot')=='role':
        p.update(route='SQL',reference='pending',role={'مشتری':'customer','مالک':'owner','نام رکورد':'record'}[q.strip(' ؟?')],clarification='none',name='')
    if re.search(r'(?<!\w)CAS-[A-Z0-9-]+',q):p.update(route='SQL',clarification='none',name=re.search(r'CAS-[A-Z0-9-]+',q)[0],role='record',requested_field='identifier')
    if 'امروز' in q:p['date_period']='today'
    if 'دیروز' in q:p['date_period']='yesterday'
    if 'شماره' in q:
        from test_stage2_owner_tools import NAME
        if NAME in q:p.update(name=NAME,role='customer')
    if explicit:
        # Explicit model choices have authority in these contract tests.
        p.update(explicit)
        if explicit.get('route') in ('CONCEPT','CAPABILITIES','GENERAL_CHAT'):p.update(name='',role='none',reference='none',clarification='none')
        if explicit.get('route')=='CLARIFY' and not state['has_current'] and 'advice' in kinds:p.update(mode='advice')
        if explicit.get('mode')=='number':p.update(clarification='number_kind',topic_action='switch')
        if explicit.get('mode')=='last':p['clarification']='last_reference'
        if explicit.get('reference')=='scope':p.update(name='',role='customer',clarification='none')
    if p['name'] and p['name']==state.get('subject',{}).get('name') and state['subject'].get('role')=='customer' and p['role']=='none':p.update(route='SQL',role='customer',clarification='none')
    if q.strip(' ؟?') in ('مشتری','مالک','نام رکورد') and state.get('pending',{}).get('slot')=='role':
        p.update(route='SQL',reference='pending',role={'مشتری':'customer','مالک':'owner','نام رکورد':'record'}[q.strip(' ؟?')],clarification='none',name='')
    if state['has_current'] and 'دقیق' in q and not p['name']:p.update(reference='current',mode='advice')
    p['pending_action']='consume' if p.get('reference')=='pending' else 'preserve' if p.get('route')=='GENERAL_CHAT' else 'clear'
    return p
