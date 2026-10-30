"""Shared owner-agent admission before existing deterministic CRM tools.

The LLM sees semantic tokens and a value-free context summary. It can agree
with a proposed tool or request clarification; it cannot grant SQL access,
change a record reference or discard a filter. Public answers use the existing
guarded conversational provider in the same service entry point.
"""
from dataclasses import dataclass
import json
from app.sql_agent.language_interpreter import contract,SafeLanguageRequest

SYSTEM=('Choose the next internal CRM conversation tool from a value-free request and server context. '
    'Return exactly one JSON object: {"tool":"read|context|clarify","use_context":true}. '
    'The proposed_tool is already checked by the local safety planner. Agree with it or choose clarify. '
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
            reply=provider.generate('CONVERSATION_REQUEST='+request.wire,system=SYSTEM,json_mode=True,max_tokens=150,timeout_seconds=timeout)
    try:value=json.loads(reply.content)
    except (ValueError,TypeError):value=None
    if (reply.finish_reason!='stop' or not isinstance(value,dict) or set(value)!={'tool','use_context'} or
            value['use_context'] is not True or value['tool'] not in (request.document()['proposed_tool'],'clarify')):
        raise ModelServiceError('AGENT_PLAN_INVALID','طرح مکالمه معتبر دریافت نشد؛ هیچ ابزار داده اجرا نشد.')
    return value['tool']==request.document()['proposed_tool']
