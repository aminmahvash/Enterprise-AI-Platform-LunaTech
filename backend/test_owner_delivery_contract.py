"""B red regressions: raw proposals, never the semantic proposal fixture."""
import json, unittest
from test_owner_llm_response import OwnerLLM

class DeliveryContract(OwnerLLM):
 def raw_proposal(self, **changes):
  value=dict(route='CLARIFY',entity='',operation='list',status='preserve',priority='preserve',sort='none',reference='none',mode='detail',limit='preserve',relationships=[],name='',role='none',topic_action='continue',clarification='missing_record',pending_action='clear',requested_field='default',date_period='none')
  value.update(changes);original=self.post.side_effect
  def delegate(url,headers,payload,**kwargs):
   if payload['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):
    return dict(choices=[dict(message=dict(content=json.dumps(value)),finish_reason='stop')],model='fixture-model')
   return original(url,headers,payload,**kwargs)
  self.post.side_effect=delegate
 def test_wrong_greeting_plan_is_not_overridden_and_valid_plan_uses_model(self):
  self.raw_proposal();self.calls.clear()
  r=self.request('سلام')
  self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])
  self.raw_proposal(route='GENERAL_CHAT',clarification='none',pending_action='preserve')
  r=self.request('سلام');self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertGreaterEqual(r['meta']['llm_calls'],1);self.assertEqual(self.calls,[])
 def test_valid_pending_role_reply_uses_raw_model_plan(self):
  from test_stage2_owner_tools import NAME
  r=self.request('تعداد تیکتهای '+NAME);self.assertEqual(r['meta']['reason'],'role_ambiguous')
  self.raw_proposal(route='SQL',entity='incident',reference='pending',role='customer',clarification='none',pending_action='consume');self.calls.clear()
  r=self.request('مشتری',sid=r['session_id'])
  self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(r['table']['rows'],[{'total_count':4}])
 def test_invalid_reference_does_not_become_current(self):
  r=self.request('آخرین تیکت');sid=r['session_id']
  self.raw_proposal(mode='advice');self.calls.clear()
  r=self.request('در یک موضوع مستقل راهنمایی کن',sid=sid)
  self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])
 def test_greeting_preserves_pending_until_role_completion(self):
  from test_stage2_owner_tools import NAME
  r=self.request('تعداد تیکتهای '+NAME);sid=r['session_id']
  before=dict(self.service.session_store.get_conversation_context(sid)['semantic_pending'])
  self.raw_proposal(route='GENERAL_CHAT',clarification='none',pending_action='preserve')
  self.request('درود',sid=sid)
  self.assertEqual(self.service.session_store.get_conversation_context(sid)['semantic_pending'],before)
  self.raw_proposal(route='SQL',entity='incident',reference='pending',role='customer',clarification='none',pending_action='consume')
  r=self.request('مشتری',sid=sid)
  self.assertEqual(r['table']['rows'],[{'total_count':4}])

 def test_failure_categories_are_distinct_in_actual_envelopes(self):
  from app.providers.base import ModelServiceError
  original=self.post.side_effect
  def broken_provider(*args,**kwargs):raise ModelServiceError('OPENAI_REQUEST_FAILED','synthetic provider failure',502)
  self.post.side_effect=broken_provider
  r=self.request('فهرست تیکت‌ها');self.assertEqual(r['meta']['error_category'],'provider_error')
  self.post.side_effect=lambda *a,**k:dict(choices=[dict(message=dict(content='{'),finish_reason='stop')])
  r=self.request('فهرست تیکت‌ها');self.assertEqual(r['meta']['error_category'],'invalid_plan')
  self.post.side_effect=original;self.raw_proposal()
  r=self.request('کدام رکورد؟');self.assertEqual(r['meta']['error_category'],'clarification')
  self.post.side_effect=original
  execute=self.executor.execute.side_effect
  try:
   self.executor.execute.side_effect=PermissionError('SYNTHETIC_REVOKED')
   r=self.request('تیکتهای باز');self.assertEqual(r['meta']['error_category'],'permission_denied');self.assertFalse(r.get('table'))
   self.executor.execute.side_effect=RuntimeError('08S01 synthetic driver failure')
   r=self.request('تیکتهای باز');self.assertEqual(r['meta']['error_category'],'sql_error');self.assertFalse(r.get('table'))
  finally:self.executor.execute.side_effect=execute
 def test_model_first_ingress_and_error_preserve_server_reference_normal_sse(self):
  from unittest.mock import patch
  for stream in (False,True):
   self.post.side_effect=self._initial_delegate
   with patch('app.services.conversation_flow.plan_turn',side_effect=AssertionError('semantic local parser forbidden')):
    first=self.request('آخرین تیکت',stream);sid=first['session_id']
    expected=self.ids(first);before=dict(self.service.session_store.get_conversation_context(sid)['dialogue_v1']['current_record'])
    execute=self.executor.execute.side_effect
    self.executor.execute.side_effect=RuntimeError('08S01 synthetic only')
    self.raw_proposal(route='SQL',entity='incident',reference='current',clarification='none')
    failed=self.request('همین رکورد را نشان بده',stream,sid)
    self.assertNotEqual(failed['meta']['status'],'done')
    self.assertEqual(self.service.session_store.get_conversation_context(sid)['dialogue_v1']['current_record'],before)
    self.executor.execute.side_effect=execute
    value=self.request('همین رکورد را نشان بده',stream,sid)
    self.assertEqual(self.ids(value),expected)
 def setUp(self):
  super().setUp();self._initial_delegate=self.post.side_effect

 def test_owner_global_fallback_never_constructs_general_sql_client(self):
  from unittest.mock import patch
  from types import SimpleNamespace
  from app.services.question_router import QuestionRoute
  self.service._sql_analytics_service=None
  route=SimpleNamespace(route=QuestionRoute.GLOBAL_SQL_ANALYTICS,confidence=1,reason='negative fixture')
  with patch('app.services.question_router.get_question_router') as router, patch('app.services.sql_analytics.SqlAnalyticsService',side_effect=AssertionError('general SQL forbidden')) as analytics:
   router.return_value.classify.return_value=route
   result=self.service._maybe_answer_global_sql('آمار همه رکوردها',[],'owner-negative',request_id='owner-negative')
   analytics.assert_not_called()
   self.assertEqual(result.meta['code'],'OUTSIDE_LOCAL_OWNER_SCOPE')
   self.assertEqual(result.meta['error_category'],'permission_denied')
   self.assertFalse(result.meta['query_executed'])

DeliveryContract=type('DeliveryContract',(DeliveryContract,),{name:None for name in dir(OwnerLLM) if name.startswith('test_')})
# Keep only tests declared here, not inherited suites.
for name,value in list(DeliveryContract.__bases__[0].__dict__.items()):
 if name.startswith('test_'):setattr(DeliveryContract,name,value)
del OwnerLLM
if __name__=='__main__':unittest.main()
