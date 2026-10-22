"""Encrypted storage + real chat endpoints/provider, synthetic transport only."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_model_selection_contract as base
import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
import httpx
from app.api import llm,chat
from app.core import auth
from app.services.cloud_connection import CloudConnectionStore
from app.providers import gemini_egress


class FreeCloudContract(base.ModelSelectionContract):
    def setUp(self):
        super().setUp()
        self.private=tempfile.TemporaryDirectory();self.addCleanup(self.private.cleanup)
        self.options=base.settings.model_copy(update={'data_dir':self.private.name,'environment':'production'})
        self.service._settings=self.options
        self.app.include_router(llm.router,prefix='/api')
        self.app.dependency_overrides[chat.get_container]=lambda:SimpleNamespace(chat_service=self.service,
            model_registry=SimpleNamespace(list=lambda:[{'id':'ModelA:1','provider':'local','available':True}]))
        for dependency in (chat.get_settings,llm.get_settings,auth.get_settings):
            self.app.dependency_overrides[dependency]=lambda:self.options
        self.local=True
        @self.app.middleware('http')
        async def local_adapter(request,call_next):
            request.state.local_test_authorized=self.local
            return await call_next(request)
        self.principal=SimpleNamespace(pair_key=lambda:'fixture:fixture')
        self.store=CloudConnectionStore(self.options)
        self.secret='SYNTHETIC_FREE_CHAT_KEY'
        self.store.save(self.principal,{'provider':'gemini','model':'fixture-cloud','enabled':True,'api_key':self.secret})
        self.ledger=Path(self.private.name)/'ledger.json'
        self.ledger.write_text(json.dumps({'limit':20,'documentation_requests':0,'used':0,'attempts':[]}))
        fixture=patch.object(gemini_egress,'MISSION_LEDGER_PATH',self.ledger);fixture.start();self.addCleanup(fixture.stop)
        self.cloud_wire=[];self.cloud_status=200;self.cloud_text='REAL_PROVIDER_SYNTHETIC_REPLY'

    def transport(self,request):
        if request.url.host=='generativelanguage.googleapis.com':
            self.cloud_wire.append(request)
            return httpx.Response(self.cloud_status,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':self.cloud_text}]}}]})
        return super().transport(request)

    def free_ask(self,stream=False,**extra):
        return self.client.post('/api/chat/stream' if stream else '/api/chat',json={
            'question':'A user-written non-sensitive question','provider_mode':'gemini','model':'fixture-cloud',
            'history':[{'role':'user','content':'UNTRUSTED_OLD_CRM_HISTORY'}],**extra})

    def test_free_chat_normal_and_sse_send_only_current_message(self):
        self.service._session_history=Mock(side_effect=AssertionError('History forbidden'))
        self.service._message_budget=Mock(side_effect=AssertionError('History forbidden'))
        with patch.object(self.agent,'answer',side_effect=AssertionError('SQL Agent forbidden')):
            for stream in (False,True):
                result=self.free_ask(stream)
                self.assertEqual(result.status_code,200,result.text)
                if stream:
                    events=[json.loads(s[6:]) for s in result.text.splitlines() if s.startswith('data: ')]
                    self.assertEqual(events[-1]['type'],'done')
                    self.assertEqual(events[-1]['status'],'done')
                    value=next(e for e in events if e['type']=='meta')
                    self.assertEqual(''.join(e['content'] for e in events if e['type']=='token'),self.cloud_text)
                else:
                    value=result.json();self.assertEqual(value['answer'],self.cloud_text)
                self.assertEqual(value['provider'],'gemini');self.assertEqual(value['model'],'fixture-cloud')
                self.assertEqual(value['meta']['route'],'FREE_CLOUD_CHAT')
                self.assertFalse(value['meta']['query_executed'])
                body=json.loads(self.cloud_wire[-1].content)
                self.assertEqual(self.cloud_wire[-1].url.path,'/v1beta/models/fixture-cloud:generateContent')
                self.assertEqual(body['contents'],[{'role':'user','parts':[{'text':'A user-written non-sensitive question'}]}])
                self.assertNotIn('systemInstruction',body)
                self.assertNotIn('UNTRUSTED_OLD_CRM_HISTORY',json.dumps(body))
                self.assertEqual(self.cloud_wire[-1].headers['x-goog-api-key'],self.secret)
        self.executor.execute.assert_not_called()
        self.assertEqual(self.wire,[])
        self.assertEqual(self.options.gemini_api_key,base.settings.gemini_api_key)

    def test_dpapi_storage_and_connection_api_never_return_key(self):
        encrypted=next((Path(self.private.name)/'private_cloud').glob('*.bin')).read_bytes()
        self.assertNotIn(self.secret.encode(),encrypted)
        result=self.client.get('/api/llm/connection')
        self.assertTrue(result.json()['key_present']);self.assertNotIn(self.secret,result.text)
        saved=self.client.put('/api/llm/connection',json={'provider':'gemini','model':'other-model','enabled':False,'api_key':''})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertNotIn(self.secret,saved.text)
        self.assertEqual(self.store.read(self.principal)['api_key'],self.secret)
        other=SimpleNamespace(pair_key=lambda:'another:principal')
        self.assertIsNone(self.store.read(other))
        self.local=False
        self.assertEqual(self.client.put('/api/llm/connection',json={'api_key':self.secret}).status_code,403)
        self.assertEqual(self.cloud_wire,[])

    def test_disabled_wrong_model_and_extra_context_never_fall_back(self):
        self.assertEqual(self.free_ask(model='wrong-model').status_code,409)
        self.assertEqual(self.free_ask(image_b64='UNAPPROVED').status_code,400)
        self.store.save(self.principal,{'provider':'gemini','model':'fixture-cloud','enabled':False,'api_key':''})
        self.assertEqual(self.free_ask().status_code,409)
        self.assertEqual(self.cloud_wire,[]);self.assertEqual(self.wire,[])
        self.executor.execute.assert_not_called()

    def test_model_list_uses_saved_connection_and_bad_cloud_store_keeps_local(self):
        result=self.client.get('/api/chat/models')
        self.assertEqual(result.status_code,200,result.text)
        rows=result.json()['models']
        saved=next(m for m in rows if m['provider']=='gemini')
        self.assertEqual(saved['id'],'fixture-cloud');self.assertTrue(saved['available'])
        self.assertNotIn(self.secret,result.text)
        invalid=self.client.put('/api/llm/connection',json={'provider':'gemini','enabled':True,
            'model':self.secret,'api_key':self.secret})
        self.assertEqual(invalid.status_code,400)
        self.assertNotIn(self.secret,invalid.text)
        next((Path(self.private.name)/'private_cloud').glob('*.bin')).write_bytes(b'invalid DPAPI')
        rows=self.client.get('/api/chat/models').json()['models']
        self.assertEqual(rows,[{'id':'ModelA:1','provider':'local','available':True}])
        self.assertEqual(self.free_ask().status_code,503)
        self.assertEqual(self.cloud_wire,[]);self.assertEqual(self.wire,[])

    def test_real_model_failures_and_empty_normal_sse_are_errors(self):
        for status in (401,404,429,503):
            self.cloud_status=status
            normal=self.free_ask()
            self.assertNotEqual(normal.status_code,200)
            self.assertNotIn(self.secret,normal.text)
            stream=self.free_ask(True)
            events=[json.loads(s[6:]) for s in stream.text.splitlines() if s.startswith('data: ')]
            self.assertEqual(events[-1]['type'],'error')
            self.assertFalse(any(e['type']=='done' for e in events))
        self.cloud_status=200;self.cloud_text=''
        self.assertEqual(self.free_ask().status_code,502)
        self.assertEqual(self.wire,[]);self.executor.execute.assert_not_called()


if __name__=='__main__': unittest.main(verbosity=2)
