"""No network, no .env: strict Gemini transport and central egress regressions."""
import sys
import socket
_REAL_SOCKET_CONNECT = socket.socket.connect  # Before isolation replaces service connect.
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_sql_agent_chat_contract  # I/O guards before app imports.
import copy
import io
import json
import logging
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from app.providers.gemini import GeminiProvider, OFFICIAL_BASE
from app.providers.gemini_egress import synthetic_scope, AttemptBudget
from app.providers.base import ModelResponse, ModelServiceError
from app.services.model_registry import ModelRegistry
import tempfile
from app.providers import gemini_egress

REAL_CLIENT = httpx.Client


class GeminiProviderContract(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(gemini_experimental_enabled=True,gemini_synthetic_fixture=True,
            environment='test',gemini_api_key='SYNTHETIC_CREDENTIAL_MARKER',gemini_model='fixture-model',
            gemini_base_url='',stream_buffer_timeout_seconds=30)
        self.sent, self.closed = [], []
        self.status, self.failure, self.callback = 200,None,None
        self.response = {'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'{"ok":true}'}]}}],
                         'usageMetadata':{'promptTokenCount':3,'candidatesTokenCount':4,'totalTokenCount':7}}
        self.budget = AttemptBudget()
        self.patch = patch.object(httpx,'Client',side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(self.transport),**kw))
        self.patch.start(); self.addCleanup(self.patch.stop)

    def transport(self,request):
        self.sent.append(request)
        if self.callback: self.callback()
        if self.failure: raise self.failure(self.settings.gemini_api_key,request=request)
        return httpx.Response(self.status,json=self.response)

    def scope(self,*texts,deadline=None,cancel=None,settings=None):
        return synthetic_scope(settings or self.settings,texts,budget=self.budget,
            deadline=deadline if deadline is not None else time.monotonic()+10,cancel_event=cancel,request_id='synthetic-request')

    def call(self,**kwargs):
        return GeminiProvider(self.settings).generate('SYNTHETIC_QUESTION',system='SYNTHETIC_SYSTEM',max_tokens=24,json_mode=True,**kwargs)

    def test_default_egress_and_frontend_fixture_claim_are_denied(self):
        for kwargs in ({},{'synthetic':True,'fixture':True}):
            with self.assertRaises(ModelServiceError) as caught: self.call(**kwargs)
            self.assertEqual(caught.exception.code,'GEMINI_DATA_EGRESS_DENIED')
        self.assertEqual(self.sent,[])

    def test_empty_base_uses_official_header_never_query_key_and_parses_usage(self):
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'):
            result = self.call()
        request = self.sent[0]
        self.assertTrue(str(request.url).startswith(OFFICIAL_BASE+'/v1beta/models/fixture-model:'))
        self.assertNotIn(self.settings.gemini_api_key,str(request.url))
        self.assertEqual(request.headers['x-goog-api-key'],self.settings.gemini_api_key)
        body = json.loads(request.content)
        self.assertEqual(body['systemInstruction']['parts'][0]['text'],'SYNTHETIC_SYSTEM')
        self.assertEqual(body['generationConfig'],{'responseMimeType':'application/json','maxOutputTokens':24})
        self.assertIsInstance(result,ModelResponse)
        self.assertEqual(json.loads(result.content),{'ok':True})
        self.assertEqual((result.provider,result.model),('gemini','fixture-model'))
        self.assertEqual(result.usage,{'input_tokens':3,'output_tokens':4,'total_tokens':7})
        self.assertEqual(self.budget.used,1)

    def test_existing_stream_fallback_returns_one_complete_model_response(self):
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'):
            chunks=list(GeminiProvider(self.settings).stream_chat(
                [{'role':'user','content':'SYNTHETIC_QUESTION'}],
                system='SYNTHETIC_SYSTEM',max_tokens=24,json_mode=True))
        self.assertEqual(len(chunks),1)
        self.assertTrue(chunks[0].done)
        self.assertEqual(json.loads(chunks[0].content),{'ok':True})
        self.assertEqual(chunks[0].provider,'gemini')
        self.assertEqual(chunks[0].usage,{'input_tokens':3,'output_tokens':4,'total_tokens':7})
        self.assertEqual(len(self.sent),1)

    def test_existing_stream_fallback_never_emits_success_after_error(self):
        for status,response,code in (
            (503,{},'GEMINI_SERVICE_ERROR'),
            (200,{'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':''}]}}]},'GEMINI_EMPTY'),
            (200,{'candidates':[{'finishReason':'MAX_TOKENS','content':{'parts':[{'text':'partial'}]}}]},'GEMINI_INCOMPLETE'),
        ):
            self.status,self.response=status,response
            with self.scope('SYNTHETIC_QUESTION'):
                stream=GeminiProvider(self.settings).stream_chat(
                    [{'role':'user','content':'SYNTHETIC_QUESTION'}],json_mode=True)
                with self.assertRaises(ModelServiceError) as caught: next(stream)
                self.assertEqual(caught.exception.code,code)
                with self.assertRaises(StopIteration): next(stream)

    def test_unsafe_base_missing_key_model_and_disabled_fail_without_network(self):
        cases = [('gemini_api_key','','GEMINI_KEY_MISSING'),('gemini_model','','GEMINI_MODEL_INVALID'),
                 ('gemini_model','SYNTHETIC_CREDENTIAL_MARKER','GEMINI_MODEL_INVALID'),('gemini_model','bad/name','GEMINI_MODEL_INVALID'),
                 ('gemini_experimental_enabled',False,'GEMINI_DISABLED')]
        for attr,value,code in cases:
            settings = copy.copy(self.settings); setattr(settings,attr,value)
            with self.assertRaises(ModelServiceError) as caught: GeminiProvider(settings)
            self.assertEqual(caught.exception.code,code)
        for base in ('http://generativelanguage.googleapis.com','https://evil.invalid','https://user:pass@generativelanguage.googleapis.com',
                     'https://generativelanguage.googleapis.com/?key=PRIVATE','https://generativelanguage.googleapis.com/v1beta/other'):
            settings = copy.copy(self.settings); settings.gemini_base_url=base
            with self.assertRaises(ModelServiceError): GeminiProvider(settings)
        self.assertEqual(self.sent,[])

    def test_auth_model_quota_and_network_failures_no_retry_no_sensitive_exception_chain(self):
        for status,code in ((401,'GEMINI_AUTH_FAILED'),(403,'GEMINI_ACCESS_DENIED'),(404,'GEMINI_MODEL_UNAVAILABLE'),
                            (429,'GEMINI_QUOTA'),(500,'GEMINI_SERVICE_ERROR')):
            self.status = status
            self.response = {'error':{'message':self.settings.gemini_api_key}}
            before = len(self.sent)
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError) as caught:
                self.call()
            self.assertEqual(caught.exception.code,code)
            self.assertNotIn(self.settings.gemini_api_key,str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(len(self.sent),before+1)
        self.status = 200
        for failure,code in ((httpx.ConnectError,'GEMINI_UNAVAILABLE'),(httpx.ReadTimeout,'GEMINI_TIMEOUT')):
            self.failure = failure
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError) as caught: self.call()
            self.assertEqual(caught.exception.code,code)
            self.assertIsNone(caught.exception.__context__)
        self.failure=None
        def unexpected(): raise RuntimeError(self.settings.gemini_api_key)
        self.callback=unexpected
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError) as caught: self.call()
        self.assertEqual(caught.exception.code,'GEMINI_CLIENT_ERROR')
        self.assertNotIn(self.settings.gemini_api_key,str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_empty_invalid_json_blocked_and_incomplete_are_not_success(self):
        variants = [({},'GEMINI_BLOCKED'),({'promptFeedback':{'blockReason':'SAFETY'}},'GEMINI_BLOCKED')]
        for text,finish,code in (('', 'STOP','GEMINI_EMPTY'),('not JSON','STOP','GEMINI_INVALID_JSON'),
                                 ('{"sql":[','MAX_TOKENS','GEMINI_INCOMPLETE'),('refused','SAFETY','GEMINI_INCOMPLETE')):
            variants.append(({'candidates':[{'finishReason':finish,'content':{'parts':[{'text':text}]}}]},code))
        for response,code in variants:
            self.response = response
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError) as caught: self.call()
            self.assertEqual(caught.exception.code,code)

    def test_malformed_response_fields_are_controlled_and_not_partial_text(self):
        variants = [{'candidates':{'x':1}},{'candidates':[None]},
                    {'candidates':[{'finishReason':'STOP','content':{'parts':[None]}}]},
                    {'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':123}]}}]}]
        for value in variants:
            self.response=value
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError): self.call()

    def test_exact_approved_texts_block_real_history_results_and_db_error(self):
        for text in ('UNAPPROVED_HISTORY','UNAPPROVED_RESULT_ROW','RAW_DB_ERROR'):
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError):
                GeminiProvider(self.settings).generate(text,system='SYNTHETIC_SYSTEM')
        self.assertEqual(self.sent,[])

    def test_production_and_wrong_settings_cannot_use_fixture_scope(self):
        settings = copy.copy(self.settings); settings.environment='production'
        with self.assertRaises(ModelServiceError):
            with self.scope('SYNTHETIC_QUESTION',settings=settings): pass
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'), self.assertRaises(ModelServiceError):
            GeminiProvider(copy.copy(self.settings)).generate('SYNTHETIC_QUESTION',system='SYNTHETIC_SYSTEM')
        self.assertEqual(self.sent,[])

    def test_pre_cancel_deadline_and_late_response_never_return_success(self):
        cancelled = Event(); cancelled.set()
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM',cancel=cancelled), self.assertRaises(ModelServiceError): self.call()
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM',deadline=time.monotonic()-1), self.assertRaises(ModelServiceError): self.call()
        self.assertEqual(self.sent,[])
        cancelled.clear(); self.callback=cancelled.set
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM',cancel=cancelled), self.assertRaises(ModelServiceError) as caught: self.call()
        self.assertEqual(caught.exception.code,'GEMINI_CANCELLED')
        self.assertEqual(len(self.sent),1)

    def test_concurrent_scopes_do_not_share_approval_or_model(self):
        def run(name):
            settings = copy.copy(self.settings); settings.gemini_model=name
            with self.scope(name,settings=settings):
                return GeminiProvider(settings).generate(name).model
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run,['model-A','model-B'])),['model-A','model-B'])
        self.assertEqual(self.budget.used,2)

    def test_budget_and_logs_never_include_secret_or_payload(self):
        self.budget = AttemptBudget(limit=1)
        stream = io.StringIO(); handler=logging.StreamHandler(stream)
        log = logging.getLogger('app.providers.gemini'); log.addHandler(handler); log.setLevel(logging.INFO)
        self.addCleanup(log.removeHandler,handler)
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'):
            self.call()
            with self.assertRaises(ModelServiceError): self.call()
        serialized = stream.getvalue()+json.dumps(self.budget.records)
        for private in (self.settings.gemini_api_key,'SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'):
            self.assertNotIn(private,serialized)
        self.assertEqual(len(self.sent),1)

    def test_list_failure_does_not_assert_inference_permission(self):
        self.status = 403
        with self.scope(), self.assertRaises(ModelServiceError): GeminiProvider(self.settings).list_models()
        self.status = 200
        with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'): self.call()
        self.assertEqual(len(self.sent),2)

    def test_registry_displays_native_gemini_without_granting_app_access(self):
        settings=copy.copy(self.settings)
        settings.openai_api_key=settings.openai_base_url=''
        with patch.object(ModelRegistry,'_ollama_installed',return_value={}):
            for enabled in (False,True):
                settings.gemini_experimental_enabled=enabled
                rows=ModelRegistry(settings).list()
                gemini=next(m for m in rows if m['provider']=='gemini')
                self.assertEqual(gemini['id'],settings.gemini_model)
                self.assertFalse(gemini['available'])
                self.assertTrue(gemini['reason'])
                self.assertNotIn(settings.gemini_api_key,json.dumps(rows))
                legacy=next(m for m in rows if m['id']=='gemini-2.5-flash')
                self.assertEqual(legacy['provider'],'openai')
        self.assertEqual(self.sent,[])

    def test_registry_never_exposes_invalid_or_credential_model_setting(self):
        settings=copy.copy(self.settings)
        settings.openai_api_key=settings.openai_base_url=''
        with patch.object(ModelRegistry,'_ollama_installed',return_value={}):
            for value in ('',None,'bad/name',settings.gemini_api_key):
                settings.gemini_model=value
                rows=ModelRegistry(settings).list()
                self.assertFalse(any(m['provider']=='gemini' for m in rows))
                self.assertNotIn(settings.gemini_api_key,json.dumps(rows))
        self.assertEqual(self.sent,[])

    def test_diagnostics_keep_only_safe_phase_and_error_enums(self):
        self.status=503
        self.response={'error':{'status':'UNAVAILABLE','message':self.settings.gemini_api_key}}
        def traced(request):
            hook=request.extensions['trace']
            hook('connection.start_tls.complete',{'headers':self.settings.gemini_api_key})
            hook('untrusted_'+self.settings.gemini_api_key,{})
            return self.transport(request)
        with patch.object(httpx,'Client',side_effect=lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(traced),**kw)):
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'),self.assertRaises(ModelServiceError): self.call()
        record=self.budget.records[0]
        self.assertEqual(record['upstream_error_status'],'UNAVAILABLE')
        self.assertEqual(set(record['transport_phases_ms']),{'connection.start_tls.complete'})
        self.assertNotIn(self.settings.gemini_api_key,json.dumps(record))

    def test_untrusted_error_details_do_not_change_http_failure_or_leak(self):
        self.status=503
        for status in ([self.settings.gemini_api_key],self.settings.gemini_api_key):
            self.response={'error':{'status':status,'message':self.settings.gemini_api_key}}
            with self.scope('SYNTHETIC_QUESTION','SYNTHETIC_SYSTEM'),self.assertRaises(ModelServiceError) as caught: self.call()
            self.assertEqual(caught.exception.code,'GEMINI_SERVICE_ERROR')
            record=self.budget.records[-1]
            self.assertNotIn('upstream_error_status',record)
            self.assertNotIn(self.settings.gemini_api_key,json.dumps(record))


class GeminiPanelHealthContract(unittest.TestCase):
    def setUp(self):
        # Existing isolated endpoint bootstrap permits only asyncio's control
        # socketpair; all service networking and real .env/DB remain forbidden.
        import test_model_selection_contract
        test_model_selection_contract._stdlib_connect = _REAL_SOCKET_CONNECT
        from app.core.config import Settings
        from app.core import auth
        from app.api import llm
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from datetime import datetime,timedelta,timezone
        self.llm=llm
        self.settings=Settings(_env_file=None,environment='test',gemini_experimental_enabled=True,
            gemini_synthetic_fixture=True,gemini_model='fixture-gemini',gemini_api_key='SYNTHETIC_CREDENTIAL_MARKER',
            pilot_allowlist_json=json.dumps({'fixture:fixture':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()}))
        self.authorized,self.local=True,True
        self.status,self.sent=200,[]
        self.reply={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'OK'}]}}]}
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'ledger.json'
        self.initial={'limit':20,'documentation_requests':5,'used':10,'attempts':[{'attempt':i} for i in range(1,6)]}
        self.path.write_text(json.dumps(self.initial))
        self.app=FastAPI();self.app.include_router(llm.router,prefix='/api')
        self.app.dependency_overrides[llm.get_settings]=lambda:self.settings
        self.app.dependency_overrides[auth.get_settings]=lambda:self.settings
        @self.app.middleware('http')
        async def trusted_test_adapter(request,call_next):
            if self.authorized: request.state.authenticated_principal=auth.Principal('fixture','fixture')
            request.state.local_test_authorized=self.local
            return await call_next(request)
        self.client=TestClient(self.app);self.addCleanup(self.client.close)
        def transport(request):
            self.sent.append(request)
            return httpx.Response(self.status,json=self.reply)
        for fixture in (
            patch.object(gemini_egress,'MISSION_LEDGER_PATH',self.path),
            patch.object(httpx,'Client',side_effect=lambda **kw:REAL_CLIENT(transport=httpx.MockTransport(transport),**kw)),
        ):
            fixture.start();self.addCleanup(fixture.stop)

    def ask(self,**extra):
        return self.client.post('/api/llm/health',json={'provider':'gemini',**extra})

    def test_fixed_text_reaches_real_provider_and_returns_actual_response(self):
        result=self.ask()
        self.assertEqual(result.status_code,200,result.text)
        value=result.json()
        self.assertEqual((value['provider'],value['model'],value['response'],value['dataset']),
                         ('gemini','fixture-gemini','OK','synthetic'))
        self.assertTrue(value['request_id'])
        self.assertEqual(value['budget_used'],11)
        payload=json.loads(self.sent[0].content)
        self.assertEqual(payload['contents'][0]['parts'][0]['text'],gemini_egress.SYNTHETIC_PROBE_TEXT)
        self.assertNotIn('systemInstruction',payload)
        self.assertEqual(len(self.sent),1)
        self.assertEqual(json.loads(self.path.read_text())['used'],11)

    def test_auth_local_boundary_and_extra_crm_inputs_fail_before_network(self):
        self.authorized=False
        self.assertEqual(self.ask().status_code,401)
        self.authorized=True;self.local=False
        self.assertEqual(self.ask().status_code,403)
        self.local=True
        for field in ('prompt','history','synthetic','model','sql'):
            self.assertEqual(self.ask(**{field:'UNAPPROVED'}).status_code,422)
        self.assertEqual(self.sent,[])
        self.assertEqual(json.loads(self.path.read_text())['used'],10)

    def test_production_missing_flags_and_api_errors_are_not_success(self):
        self.settings.environment='production'
        self.assertEqual(self.ask().status_code,403)
        self.settings.environment='test';self.settings.gemini_experimental_enabled=False
        self.assertEqual(self.ask().status_code,403)
        self.assertEqual(self.sent,[])
        self.settings.gemini_experimental_enabled=True;self.status=503
        self.reply={'error':{'status':'UNAVAILABLE','message':self.settings.gemini_api_key}}
        result=self.ask()
        self.assertEqual(result.status_code,503)
        self.assertNotIn(self.settings.gemini_api_key,result.text)
        self.assertNotIn('response',result.json())
        self.assertEqual(json.loads(self.path.read_text())['used'],11)

    def test_invalid_empty_output_never_becomes_success(self):
        for text in ('','not the expected synthetic response'):
            self.reply={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':text}]}}]}
            self.assertEqual(self.ask().status_code,502)

    def test_ledger_missing_corrupt_exhausted_and_locked_never_fall_back(self):
        self.path.write_text('broken JSON')
        self.assertEqual(self.ask().status_code,503)
        self.path.unlink()
        self.assertEqual(self.ask().status_code,503)
        self.path.write_text(json.dumps({'limit':20,'used':20,'documentation_requests':20,'attempts':[]}))
        self.assertEqual(self.ask().status_code,429)
        self.path.with_suffix('.lock').write_text('another explicit probe')
        self.assertEqual(self.ask().status_code,409)
        self.assertEqual(self.sent,[])

    def test_web_and_cli_share_one_exclusive_budget(self):
        with gemini_egress.recorded_budget(self.path):
            self.assertEqual(self.ask().status_code,409)
        self.assertEqual(self.ask().status_code,200)
        with gemini_egress.recorded_budget(self.path) as budget:
            self.assertEqual(budget.used,11)
            budget.reserve('synthetic-cli-fixture','fixture-gemini')
        self.assertEqual(json.loads(self.path.read_text())['used'],12)


if __name__=='__main__': unittest.main(verbosity=2)
