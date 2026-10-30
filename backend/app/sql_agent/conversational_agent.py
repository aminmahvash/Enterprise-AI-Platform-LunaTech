"""Shared owner-agent admission before existing deterministic CRM tools.

The LLM sees semantic tokens and a value-free context summary. It can agree
with a proposed tool or request clarification; it cannot grant SQL access,
change a record reference or discard a filter. Public answers use the existing
guarded conversational provider in the same service entry point.
"""
from dataclasses import dataclass
import json
from app.sql_agent.language_interpreter import contract,SafeLanguageRequest

SYSTEM=('Interpret the CRM request and server context into a validated semantic proposal. '
    'Return one JSON object with exactly these keys: route, entity, operation, status, priority, sort, reference, mode, limit, relationships. '
    'route is SQL or CLARIFY; entity is an approved logical name or empty; operation is list or count; '
    'status is preserve, open or all; priority is preserve, high, normal, low or all; '
    'sort is none, created or priority; reference is null, current or a 1-based ordinal; '
    'mode is detail, summary or advice; limit is null or a positive integer up to 20; relationships must be []. '
    'The proposed_tool is only a hint, not a decision to echo: repair a mistaken local interpretation using semantic tokens. '
    'For a list follow-up keep the previous entity, filters and limit unless explicitly changed. '
    'First/second refer to the original active list; advice refers to the current record, never a new list. '
    'A priority plus relative/list/sort token means ordering, not an implicit high-priority filter. '
    'Unknown value tokens require clarification; do not equate answered with owner, assigned or resolved. '
    'Unknown token values stay server-side and must not be invented. Never output SQL, identifiers or data. '
    'A read tool still validates the full local question, permissions and catalog before executing. '
    'Context tool uses the current record or successful result without dropping the original list.')


@dataclass(frozen=True)
class SafeTurnRequest:
    wire: str

    def document(self):
        doc=json.loads(self.wire)
        if set(doc)!={'request','proposed_tool','state'} or doc['proposed_tool'] not in ('read','context','clarify'):
            raise ValueError('AGENT_CONTRACT')
        request=SafeLanguageRequest(json.dumps(doc['request'])).document()
        state=doc['state']
        if set(state)!={'has_current','has_pending','has_list','has_scope'} or any(type(v) is not bool for v in state.values()):
            raise ValueError('AGENT_CONTRACT')
        return doc


def prepare(question,snapshot,plan,context):
    state=(context or {}).get('dialogue_v1') or {}
    request=contract(question,snapshot,plan).document()
    request['context']['has_current']=bool(state.get('current_record'))
    tool='read' if plan.route in ('DATA','ROW_DETAIL') else 'context' if plan.route=='LOCAL' else 'clarify'
    value=SafeTurnRequest(json.dumps(dict(request=request,proposed_tool=tool,state=dict(
        has_current=bool(state.get('current_record')),has_pending=bool((context or {}).get('semantic_pending')),
        has_list=bool(state.get('row_reference')),has_scope=bool(state.get('sql')))),ensure_ascii=True))
    value.document();return value


def admit(policy,request,*,snapshot,rid,timeout,cancel_event=None):
    from app.providers.base import ModelServiceError
    from app.services.gates import provider_call
    from app.sql_agent.trace import event,stage_timer
    if cancel_event is not None and cancel_event.is_set():raise ModelServiceError('REQUEST_CANCELLED','درخواست متوقف شد.')
    provider=policy.create_conversation_agent(request,request_snapshot=snapshot)
    with provider_call('owner-conversation-agent',cancel_event=cancel_event):
        event(rid,'llm_called',stage='conversation_agent')
        with stage_timer(rid,'conversation_agent'):
            reply=provider.generate('CONVERSATION_REQUEST='+request.wire,system=SYSTEM,json_mode=True,max_tokens=700,timeout_seconds=timeout)
    try:value=json.loads(reply.content)
    except (ValueError,TypeError):value=None
    if reply.finish_reason!='stop' or not isinstance(value,dict):
        raise ModelServiceError('AGENT_PLAN_INVALID','طرح مکالمه معتبر دریافت نشد؛ هیچ ابزار داده اجرا نشد.')
    # Older delegates may still return the original bounded tool agreement.
    # It has no authority to change a plan, filter or reference.
    if set(value)=={'tool','use_context'}:
        if value['use_context'] is not True or value['tool'] not in (request.document()['proposed_tool'],'clarify'):
            raise ModelServiceError('AGENT_PLAN_INVALID','طرح ابزار معتبر نیست.')
        return value['tool']==request.document()['proposed_tool']
    expected={'route','entity','operation','status','priority','sort','reference','mode','limit','relationships'}
    choices=dict(route=('SQL','CLARIFY'),operation=('list','count'),status=('preserve','open','all'),
        priority=('preserve','high','normal','low','all'),sort=('none','created','priority'),mode=('detail','summary','advice'))
    ref=value.get('reference');limit=value.get('limit')
    if (set(value)!=expected or any(value[k] not in allowed for k,allowed in choices.items()) or
            value['relationships']!=[] or value['entity'] not in ('',*request.document()['request']['schema']) or
            not (ref is None or ref=='current' or type(ref) is int and 1<=ref<=20) or
            not (limit is None or type(limit) is int and 1<=limit<=20)):
        raise ModelServiceError('AGENT_PLAN_INVALID','طرح معنایی خارج از قرارداد است.')
    return value


def resolve(proposal,request,snapshot,plan,context):
    """A proposal can repair language; only server state can select an ID."""
    from dataclasses import replace
    from app.sql_agent.language_interpreter import canonical
    from app.providers.base import ModelServiceError
    doc=request.document()['request'];kinds={t['kind'] for t in doc['tokens']}
    if proposal['route']=='CLARIFY':return replace(plan,route='CLARIFY',answer='منبع، مرجع یا نقش شرط‌های سؤال روشن نیست؛ لطفاً آن را مشخص کنید.',reason='agent_clarification')
    state=(context or {}).get('dialogue_v1') or {};ref=proposal['reference']
    if ref is not None:
        reference=state.get('row_reference');current=state.get('current_record') or {}
        explicit=[i for i,k in enumerate(('first','second','third')) if k in kinds]
        if (doc['unknown_values'] and plan.route!='ROW_DETAIL') or not reference or proposal['entity']!=reference['entity']:
            raise ModelServiceError('AGENT_REFERENCE_INVALID','مرجع قابل اثبات نیست.')
        if ref=='current':
            if explicit or not current or not kinds&{'current','advice','detail','summary'}:raise ModelServiceError('AGENT_REFERENCE_INVALID','رکورد جاری قابل اثبات نیست.')
            index=current['index']
        else:
            if len(explicit)!=1 or ref!=explicit[0]+1:raise ModelServiceError('AGENT_REFERENCE_INVALID','شماره ردیف با سؤال یکسان نیست.')
            index=ref-1
        mode=proposal['mode']
        if mode=='advice' and 'advice' not in kinds or mode=='summary' and 'summary' not in kinds:
            raise ModelServiceError('AGENT_REFERENCE_INVALID','نوع پاسخ با سؤال یکسان نیست.')
        from app.sql_agent.catalog import _freeze
        return replace(plan,route='ROW_DETAIL',row_reference=_freeze(reference),row_index=index,row_mode=mode)
    if plan.route in ('LOCAL','ROW_DETAIL','CLARIFY'):return plan
    semantic={k:v for k,v in proposal.items() if k!='relationships'}
    if semantic['mode']=='advice':semantic['mode']='detail'
    rewritten=canonical(semantic,SafeLanguageRequest(json.dumps(doc)),snapshot,plan)
    if rewritten is not None:return replace(plan,question=rewritten,route='DATA')
    # Unresolved values remain in the original local request and face every
    # existing role, filter, relationship and authorization guard. No model
    # fragment is spliced into SQL or used as a broader replacement question.
    return plan
