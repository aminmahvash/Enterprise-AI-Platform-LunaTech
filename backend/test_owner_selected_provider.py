"""Selection at the real owner endpoint; isolated SQL/provider fixtures only."""
import json,unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
from datetime import datetime,timezone,timedelta
from fastapi.testclient import TestClient
from app.providers.base import ModelResponse,ModelServiceError
from app.sql_agent.owner_session import create_session_app
from app.sql_agent.trace import measured_request
from test_owner_llm_response import OwnerLLM

class Selected(OwnerLLM):
 def test_local_selection_reaches_coordinator_writer_and_shared_metrics_normal_sse(self):
  local=dict(id='local:qwen2.5:7b',provider='local',model='qwen2.5:7b')
  self.policy.profiles=(*self.policy.profiles,local)
  from app.providers.ollama import OllamaProvider
  original=self.policy.factory.create_from_profile.side_effect
  self.policy.factory.create_from_profile.side_effect=lambda p:OllamaProvider(self.agent._settings,model=p['model']) if p['provider']=='local' else original(p)
  self.agent._settings.pilot_allowed_models='qwen2.5:7b'
  chosen=self.policy.for_profile(local)
  self.assertIs(chosen._lock,self.policy._lock);chosen.calls+=1
  self.assertEqual(self.policy.calls,1)
  with self.assertRaises(ModelServiceError):self.policy.for_profile(dict(local,base_url='http://unapproved'))
  app=create_session_app(self.agent._settings,self.principal,SimpleNamespace(chat_service=self.service,
    model_registry=SimpleNamespace(list=lambda:[]),owner_profiles=[self.profile,local]),self.profile,
    expires_at=datetime.now(timezone.utc)+timedelta(hours=1))
  async def loopback(scope,receive,send):await app({**scope,'client':('127.0.0.1',51001)},receive,send)
  selected=[]
  def generate(provider,messages,**kw):
   selected.append(provider.model)
   text=messages[-1]['content']
   if text.startswith('CONVERSATION_REQUEST='):
    schema=kw['json_schema']['schema']['properties'];doc=json.loads(text.split('=',1)[1])
    if doc['state'].get('semantic_contract'):
     from test_semantic_model_fixture import proposal_for
     return ModelResponse(json.dumps(proposal_for(doc,self.store.apply(self.snapshot))),provider='local',model=provider.model,finish_reason='stop')
    value={k:([] if k=='relationships' else spec['enum'][0]) for k,spec in schema.items()};value['route']='SQL'
    current=doc['request']['context']['entity']
    if current and current in schema['entity']['enum']:value['entity']=current
    answer=json.dumps(value)
   else:
    doc=json.loads(text);self.assertIn('DISK_SPACE_CONTEXT_SENTINEL',doc['record']['Description']);answer='LOCAL_GROUNDED_RECORD_SENTINEL'
   return ModelResponse(answer,provider='local',model=provider.model,finish_reason='stop')
  with TestClient(loopback,base_url='http://127.0.0.1:18001',headers={'Origin':'http://127.0.0.1:18001'}) as http,patch('app.providers.ollama.OllamaProvider._request',new=generate),patch('app.services.model_registry.ModelRegistry.installed_models',return_value={'qwen2.5:7b':dict(name='qwen2.5:7b',capabilities=['completion'])}):
   self.assertEqual(http.post('/api/local-owner/bootstrap',json={'bootstrap':app.state.owner_sessions.issue_bootstrap()}).status_code,200)
   def ask(q,sid,stream):
    response=http.post('/api/chat/stream' if stream else '/api/chat',json=dict(question=q,session_id=sid,provider_mode='local',model=local['model'],connection_id=local['id'],date_filter='all'))
    self.assertEqual(response.status_code,200,response.text)
    if not stream:return response.json()
    events=[json.loads(l[6:]) for l in response.text.splitlines() if l.startswith('data: ')]
    self.assertEqual(sum(e['type']=='done' for e in events),1)
    return next(e for e in events if e['type']=='meta')
   for stream in (False,True):
    first=ask('آخرین تیکت',None,stream);self.assertEqual(first['meta']['status'],'done',first['meta'])
    detail=ask('اولی را توضیح بده',first['session_id'],stream);self.assertEqual(detail['meta']['status'],'done',detail['meta'])
    value=ask('چی جوابشو بدم؟',first['session_id'],stream)
    self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertTrue(value['meta']['analysis_grounded']);self.assertEqual(value['model'],local['model'])
  self.post.assert_not_called();self.assertGreaterEqual(len(selected),4);self.assertEqual(set(selected),{local['model']})
  self.assertEqual(self.policy.metrics()['provider_calls'],1+len(selected))

class Transport(unittest.TestCase):
 def test_strict_owner_dispatch_preserves_explicit_profile_and_error(self):
  from app.core.config import Settings
  from app.services.current_message_intent import GENERAL_SYSTEM_PROMPT
  from app.sql_agent.owner_provider import OwnerProviderFactory
  primary=dict(provider='gemini',model='test-primary',base_url='https://generativelanguage.googleapis.com')
  alternate=dict(provider='custom',model='test-alternate',base_url='https://api.groq.com')
  factory=Mock()
  factory.create_from_profile.return_value.generate.side_effect=ModelServiceError('GEMINI_TIMEOUT','temporary',503)
  policy=OwnerProviderFactory(Settings(_env_file=None),primary,factory=factory,profiles=[alternate],
      catalog_llm=True,selected_model_only=True)
  self.assertIsNone(policy.chain)
  self.assertIsNone(policy.for_profile(alternate).chain)
  with patch.object(policy,'_approved_language_destination',return_value=True):
   public=policy.create_general('سلام')
  with self.assertRaisesRegex(ModelServiceError,'temporary'):
   public.generate('سلام',system=GENERAL_SYSTEM_PROMPT)
  factory.create_from_profile.assert_called_once_with(primary)
  factory.create_from_profile.return_value.generate.assert_called_once()

 def test_local_timeout_schema_finish_and_actual_attempt_are_preserved(self):
  from app.core.config import Settings
  from app.providers.ollama import OllamaProvider
  settings=Settings(_env_file=None,ollama_timeout=0)
  provider=OllamaProvider(settings,model='qwen2.5:7b')
  client=Mock();client.__enter__=Mock(return_value=client);client.__exit__=Mock(return_value=False)
  response=Mock(status_code=200);response.json.return_value=dict(model=provider.model,message=dict(content='{}'),done=True,done_reason='stop')
  client.post.return_value=response
  with patch('app.providers.ollama.httpx.Client',return_value=client) as factory,measured_request('local-fixture') as counts:
   value=provider.generate('SYNTHETIC',json_mode=True,json_schema={'type':'object'},timeout_seconds=3)
   self.assertEqual(value.finish_reason,'stop');self.assertEqual(counts['external_model_attempts'],1)
   self.assertEqual(factory.call_args.kwargs['timeout'],3);self.assertEqual(client.post.call_args.kwargs['json']['format'],{'type':'object'})
   client.post.side_effect=__import__('httpx').ReadTimeout('synthetic')
   with self.assertRaises(ModelServiceError):provider.generate('SYNTHETIC',timeout_seconds=1)
   self.assertEqual(counts['external_model_attempts'],2)

def load_tests(loader,tests,pattern):return unittest.TestSuite([Selected('test_local_selection_reaches_coordinator_writer_and_shared_metrics_normal_sse'),loader.loadTestsFromTestCase(Transport)])
if __name__=='__main__':unittest.main()
