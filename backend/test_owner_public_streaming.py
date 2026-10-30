"""Real owner stream orchestration; synthetic HTTP wire and no network."""
import json,unittest,uuid
from threading import Event
from unittest.mock import patch,MagicMock
import test_owner_general_chat as base

def chunk(text='',finish=None):return dict(choices=[dict(delta=dict(content=text),finish_reason=finish)])

class OwnerPublicStreaming(base.GeneralChat):
    def test_public_tokens_arrive_before_provider_finishes_and_commit_once(self):
        entered=Event();release=Event();finished=Event()
        def wire(*a,**k):
            entered.set();yield chunk('بخش اول ')
            self.assertTrue(release.wait(4));yield chunk('و بخش دوم.');yield chunk(finish='stop')
            finished.set();yield None
        sid=str(uuid.uuid4());self.service.session_store.bind_session(sid,self.principal.organization_id,self.principal.user_id)
        with patch.object(base.OpenAIProvider,'_post_chat_stream',side_effect=wire,create=True):
            stream=self.service.stream_ask('داینامیکس را توضیح بده',session_id=sid,provider_mode='local',model_override='ModelA:1',
                request_id='synthetic-stream-progress',principal=self.principal)
            events=[]
            try:
                for event in stream:
                    events.append(event)
                    if event['type']=='chunk':break
                self.assertTrue(entered.is_set());self.assertFalse(finished.is_set())
                self.assertEqual(events[-1]['content'],'بخش اول ')
                release.set();events.extend(stream)
            finally:release.set();stream.close()
        self.assertEqual(sum(e['type']=='done' for e in events),1)
        self.assertEqual(events[-1]['status'],'done')
        self.assertEqual(len(self.service.session_store.get(sid)),2)
        self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_missing_provider_terminal_keeps_partial_as_error_and_does_not_commit_success(self):
        def wire(*a,**k):yield chunk('متن عمومی ناتمام ساختگی')
        with patch.object(base.OpenAIProvider,'_post_chat_stream',side_effect=wire,create=True):
            r,events=self.turn('داینامیکس را توضیح بده',True)
        self.assertNotEqual(r['meta']['status'],'done',r)
        self.assertEqual(sum(e['type']=='done' for e in events),1)
        self.assertEqual(len(self.service.session_store.get(r['session_id'])),0)
        self.executor.execute.assert_not_called()

    def test_stream_uses_exact_approved_profile_endpoint_credentials_and_finish_reason(self):
        self.stream_transport_patch.stop()
        provider=base.OpenAIProvider(self.agent._settings,model='fixture-model',api_key='SYNTHETIC_PROFILE_KEY',base_url='https://api.groq.com/openai/v1',provider_name='custom')
        response=MagicMock();response.status_code=200
        response.iter_lines.return_value=iter(['data: '+json.dumps(chunk('پاسخ ساختگی.')),
            'data: '+json.dumps(chunk(finish='stop')),'data: [DONE]'])
        client=MagicMock();client.stream.return_value.__enter__.return_value=response
        with patch('app.providers.openai.httpx.Client') as ctor:
            ctor.return_value.__enter__.return_value=client
            events=list(provider.stream_chat([dict(role='user',content='سلام')],system='راهنمای عمومی ساختگی',max_tokens=300,timeout_seconds=10))
        args,kwargs=client.stream.call_args
        self.assertEqual(args[:2],('POST','https://api.groq.com/openai/v1/chat/completions'))
        self.assertEqual(kwargs['headers']['Authorization'],'Bearer SYNTHETIC_PROFILE_KEY')
        self.assertEqual(events[-1].finish_reason,'stop');self.assertTrue(events[-1].done)

    def test_cancel_after_first_piece_does_not_commit_partial_success(self):
        cancel=Event();release=Event();closed=Event()
        def wire(*a,**k):
            try:
                yield chunk('قطعهٔ ساختگی ')
                release.wait(3);yield chunk('ادامه');yield chunk(finish='stop');yield None
            finally:closed.set()
        sid=str(uuid.uuid4());self.service.session_store.bind_session(sid,self.principal.organization_id,self.principal.user_id)
        with patch.object(base.OpenAIProvider,'_post_chat_stream',side_effect=wire):
            gen=self.service.stream_ask('داینامیکس را توضیح بده',session_id=sid,provider_mode='local',model_override='ModelA:1',
                request_id='synthetic-stream-cancel',principal=self.principal,cancel_event=cancel)
            try:
                events=[]
                for e in gen:
                    events.append(e)
                    if e['type']=='chunk':break
                cancel.set();events.extend(gen)
            finally:release.set();gen.close()
        self.assertTrue(closed.wait(3));self.assertEqual(sum(e['type']=='done' for e in events),1)
        self.assertTrue(events[-1]['cancelled']);self.assertEqual(self.service.session_store.get(sid),[])

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(OwnerPublicStreaming(name) for name in sorted(OwnerPublicStreaming.__dict__) if name.startswith('test_'))

if __name__=='__main__':unittest.main()
