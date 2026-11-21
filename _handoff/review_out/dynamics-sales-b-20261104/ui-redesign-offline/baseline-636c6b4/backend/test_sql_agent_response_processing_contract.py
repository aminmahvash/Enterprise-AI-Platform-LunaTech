"""Synthetic response/error controls, NOT a reproduction or fix of Q096.

Historical SQL, returned projection and stack are absent from supplied reports.
The explicit-name projection here is deliberately synthetic. Fault injection
checks existing generic handling; it does not establish the historical cause.
"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_sql_agent_stabilization_intents as fixture
import json
import unittest
from unittest.mock import patch
from sqlglot.errors import ParseError
from app.sql_agent.executor import ExecutionResult
from app.api import chat as api
from app.services.gates import stream_gate


class ResponseProcessingContract(unittest.TestCase):
    setUp = fixture.IntentAcceptance.setUp
    ask = fixture.IntentAcceptance.ask
    visible = fixture.IntentAcceptance.visible
    generate = fixture.IntentAcceptance.generate
    execute = fixture.IntentAcceptance.execute
    transport = fixture.IntentAcceptance.transport
    execute_fixture = fixture.IntentAcceptance.execute_fixture

    def projection(self):
        self.queries=["SELECT TOP 2 ContactId,EMailAddress1 FROM dbo.Contact WHERE FullName=N'مخاطب نمونه' ORDER BY ContactId"]
        self.executor.execute.side_effect=lambda *a,**k: ExecutionResult(True,['ContactId','EMailAddress1'],[
            {'ContactId':'00000000-0000-0000-0000-000000000001','EMailAddress1':'sample@example.invalid'}],False,'',1)

    def test_synthetic_contact_projection_in_normal_sse_and_context(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                self.projection()
                self.provider.generate.reset_mock();self.executor.execute.reset_mock()
                result,answer,_=self.visible('فهرست مخاطبان با نام «مخاطب نمونه»',stream)
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertIn('sample@example.invalid',answer)
                self.assertEqual(self.provider.generate.call_count,1)
                self.assertEqual(self.executor.execute.call_count,1)
                self.assertEqual(self.service._sessions.get(result['session_id'])[-1]['content'],answer)
                context=self.service._sessions.get_conversation_context(result['session_id'])
                self.assertEqual(context['last_record']['entity'],'contact')

    def test_injected_post_sql_formatting_failure_keeps_history_empty(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                self.projection();self.executor.execute.reset_mock()
                with patch('app.sql_agent.formatter.result_display',side_effect=ParseError('synthetic parser failure')):
                    result,answer,events=self.visible('فهرست مخاطبان با نام «مخاطب نمونه»',stream)
                self.assertEqual(self.executor.execute.call_count,1)
                self.assertEqual(result['meta']['status'],'pipeline_failed')
                self.assertEqual(result['meta']['exc_type'],'ParseError')
                self.assertFalse(result['meta']['query_executed'])
                self.assertNotIn('sample@example.invalid',answer)
                self.assertEqual(self.service._sessions.get(result['session_id']),[])
                if stream:self.assertEqual(events[-1]['status'],'pipeline_failed')

    def test_injected_producer_exception_emits_error_and_releases_stream(self):
        for stream in (False,True):
            rid='synthetic-parser-error-'+str(stream)
            active_before=stream_gate().stats()['active']
            with patch.object(self.service,'_personal_sql_answer',side_effect=ParseError('synthetic parser failure')):
                response=self.client.post('/api/chat/stream' if stream else '/api/chat',json=dict(
                    question='فهرست اشخاص',provider_mode='local',model='ModelA:1',request_id=rid))
            if stream:
                events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                self.assertEqual(events[-1]['type'],'error')
                self.assertEqual(events[-1]['code'],'stream_failed')
                self.assertFalse(any(e['type']=='done' for e in events))
            else:self.assertEqual(response.status_code,502)
            self.assertNotIn('synthetic parser failure',response.text)
            self.assertNotIn(rid,api._ACTIVE_STREAMS)
            self.assertEqual(stream_gate().stats()['active'],active_before)
        self.executor.execute.assert_not_called()
        self.assertFalse(any(self.service._sessions._sessions.values()))


if __name__=='__main__':
    # Diagnostic replay, not a passing/skip test labeled as historical coverage.
    probe=ResponseProcessingContract('test_synthetic_contact_projection_in_normal_sse_and_context')
    probe.setUp()
    try:
        probe.projection()
        observed=[]
        for stream in (False,True):
            result,_,_=probe.visible('ایمیل مخاطب مخاطب نمونه چیست؟',stream)
            observed.append(dict(stream=stream,status=result['meta']['status'],
                llm_calls=result['meta']['llm_calls'],data_reads=result['meta']['data_reads']))
        print('Q096_REPLAY_NOT_REPRODUCED '+json.dumps(observed))
    finally:probe.doCleanups()
    unittest.main()
