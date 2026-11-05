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

 def test_rotated_owner_key_is_used_in_normal_and_sse_without_shared_store(self):
  from dataclasses import replace
  from types import SimpleNamespace
  from datetime import datetime,timezone,timedelta
  from fastapi.testclient import TestClient
  from unittest.mock import patch
  from app.sql_agent.owner_session import create_session_app
  rotated=dict(self.profile,api_key='ROTATED_FIXTURE_ONLY');self.policy.profile=rotated;self.policy.profiles=(rotated,)
  principal=replace(self.principal,auth_source='local_owner_session')
  app=create_session_app(self.agent._settings,principal,SimpleNamespace(chat_service=self.service,model_registry=SimpleNamespace(list=lambda:[]),owner_profiles=[rotated]),rotated,expires_at=datetime.now(timezone.utc)+timedelta(hours=1))
  async def loopback(scope,receive,send):await app({**scope,'client':('127.0.0.1',51001)},receive,send)
  with TestClient(loopback,base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'}) as http,patch('app.services.cloud_connection.CloudConnectionStore',side_effect=AssertionError('shared credential store forbidden')):
   self.assertEqual(http.post('/api/local-owner/bootstrap',json={'bootstrap':app.state.owner_sessions.issue_bootstrap()}).status_code,200)
   for stream in (False,True):
    response=http.post('/api/chat/stream' if stream else '/api/chat',json=dict(question='آخرین تیکت',provider_mode=rotated['provider'],model=rotated['model'],connection_id=rotated['id'],date_filter='all'))
    self.assertEqual(response.status_code,200)
    value=next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ') and json.loads(line[6:]).get('type')=='meta') if stream else response.json()
    self.assertEqual(value['meta']['status'],'done',value['meta'])
   self.assertTrue(self.post.call_args_list)
   self.assertTrue(all(call.args[1]['Authorization']=='Bearer ROTATED_FIXTURE_ONLY' for call in self.post.call_args_list))

 def test_transient_plan_retry_once_before_sql_and_history_normal_sse(self):
  from app.providers.base import ModelServiceError
  for stream in (False,True):
   self.post.side_effect=self._initial_delegate
   first=self.request('آخرین تیکت',stream);sid=first['session_id']
   before=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
   current=dict(before['current_record']);last=dict(before['last_list'])
   count=len(self.service.session_store.get(sid));self.calls.clear()
   self.raw_proposal(route='SQL',entity='incident',reference='current',clarification='none')
   delegate=self.post.side_effect;attempts=[]
   def flaky(*args,**kwargs):
    attempts.append(1)
    if len(attempts)==1:raise ModelServiceError('OPENAI_TIMEOUT','synthetic timeout',504)
    return delegate(*args,**kwargs)
   self.post.side_effect=flaky
   value=self.request('این تیکت',stream,sid)
   self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(len(attempts),2)
   self.assertEqual(value['meta']['interpretation_attempts'],2)
   self.assertEqual(len(self.calls),1);self.assertEqual(len(self.service.session_store.get(sid)),count+2)
   after=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
   self.assertEqual(after['current_record'],current)
   self.assertEqual({k:v for k,v in after['last_list'].items() if k!='turn'},{k:v for k,v in last.items() if k!='turn'})
   self.assertEqual(after['last_list']['turn'],last['turn']+1)

 def test_permanent_plan_failures_never_retry_or_destroy_reference(self):
  from app.providers.base import ModelServiceError
  self.post.side_effect=self._initial_delegate
  first=self.request('آخرین تیکت');sid=first['session_id']
  before=self.service.session_store.get_conversation_context(sid)['dialogue_v1'];current=dict(before['current_record']);last=dict(before['last_list'])
  for code,status in [('OPENAI_QUOTA',429),('OPENAI_AUTH_FAILED',401),('MODEL_JSON_INVALID',400)]:
   self.post.reset_mock();self.calls.clear()
   self.post.side_effect=ModelServiceError(code,'synthetic permanent failure',status)
   self.request('این تیکت',sid=sid)
   self.post.assert_called_once();self.assertEqual(self.calls,[])
   after=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
   self.assertEqual(after['current_record'],current);self.assertEqual(after['last_list'],last)
  self.post.reset_mock();self.calls.clear();self.post.side_effect=ModelServiceError('OPENAI_TIMEOUT','synthetic repeated timeout',504)
  self.request('این تیکت',sid=sid)
  self.assertEqual(self.post.call_count,2);self.assertEqual(self.calls,[])

 def test_retry_after_wait_is_observed_before_the_only_retry(self):
  from app.providers.base import ModelServiceError
  from unittest.mock import patch
  failure=ModelServiceError('OPENAI_REQUEST_FAILED','synthetic temporary failure',503);failure.retry_after_seconds=3
  original=self.post.side_effect;attempts=[]
  def temporary(*args,**kwargs):
   attempts.append(1)
   if len(attempts)==1:raise failure
   return original(*args,**kwargs)
  self.post.side_effect=temporary
  with patch('time.sleep') as wait:
   value=self.request('آخرین تیکت')
  self.assertEqual(value['meta']['status'],'done');self.assertEqual(len(attempts),2);wait.assert_any_call(3)

 def test_pending_retry_keeps_original_count_and_commits_once(self):
  from app.providers.base import ModelServiceError
  from test_stage2_owner_tools import NAME
  first=self.request('تعداد تیکتهای '+NAME);sid=first['session_id'];count=len(self.service.session_store.get(sid))
  self.raw_proposal(route='SQL',entity='incident',reference='pending',role='customer',clarification='none',pending_action='consume')
  delegate=self.post.side_effect;attempts=[];self.calls.clear()
  def flaky(*args,**kwargs):
   attempts.append(1)
   if len(attempts)==1:raise ModelServiceError('OPENAI_CONNECT_ERROR','synthetic',503)
   return delegate(*args,**kwargs)
  self.post.side_effect=flaky
  result=self.request('مشتری',sid=sid)
  self.assertEqual(result['table']['rows'],[{'total_count':4}]);self.assertEqual(len(attempts),2)
  self.assertEqual(len(self.calls),2) # exact customer resolver + one COUNT, not twice
  self.assertEqual(len(self.service.session_store.get(sid)),count+2)

DeliveryContract=type('DeliveryContract',(DeliveryContract,),{name:None for name in dir(OwnerLLM) if name.startswith('test_')})
# Keep only tests declared here, not inherited suites.
for name,value in list(DeliveryContract.__bases__[0].__dict__.items()):
 if name.startswith('test_'):setattr(DeliveryContract,name,value)
del OwnerLLM
if __name__=='__main__':unittest.main()
