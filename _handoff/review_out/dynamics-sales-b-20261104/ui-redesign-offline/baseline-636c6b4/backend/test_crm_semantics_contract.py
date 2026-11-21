"""Semantic regressions through real endpoints/dispatch/validator, isolated I/O."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crm_dispatch_contract as dispatch
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from threading import Event, Lock
from uuid import UUID, uuid4
from unittest.mock import patch
from app.sql_agent import catalog


class CrmSemanticsContract(unittest.TestCase):
    ask = dispatch.CrmDispatchContract.ask

    def setUp(self):
        dispatch.CrmDispatchContract.setUp(self)
        self.forced_answer_type = None
        self.opportunity_names = {0:'پگاه',1:'پارس',2:'بازار',8:'پایان'}

    def execute_fixture(self, sql, params=None):
        result = dispatch.CrmDispatchContract.execute_fixture(self, sql, params)
        for row in result.rows:
            for key in ('incident_id','IncidentId'):
                if key in row: row[key] = str(UUID(int=int(row[key])+1))
        return result

    def transport(self, request):
        result = dispatch.CrmDispatchContract.transport(self, request)
        if request.method == 'POST' and self.forced_answer_type:
            body = result.json()
            value = json.loads(body['message']['content'])
            value['answer_type'] = self.forced_answer_type
            body['message']['content'] = json.dumps(value)
            return dispatch.httpx.Response(200, json=body)
        return result

    def test_definition_and_schema_never_retrieve_records(self):
        for stream in (False,True):
            for q in ('اینسیدنت چیه','جدول اینسیدنت چیه','فرصت یعنی چه؟'):
                with self.subTest(q=q,stream=stream):
                    _, result, events = self.ask(stream=stream, question=q)
                    self.assertEqual(result['kind'],'definition')
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertIsNone(result['table'])
                    text = ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
                    self.assertNotIn('SYNTHETIC_', text)
                    self.assertTrue(text.strip())
        self.assertEqual(self.wire,[])
        self.executor.execute.assert_not_called()

    def test_schema_discloses_only_active_verified_columns(self):
        original = catalog.get_active_sources()
        spec = dict(original.sources['incident'])
        spec['columns'] = ('Title',)
        limited = replace(original, sources=catalog._freeze({'incident':spec}))
        with patch.object(catalog,'get_active_sources',return_value=limited):
            _, result, _ = self.ask(question='جدول اینسیدنت چیه')
        self.assertIn('Title',result['answer'])
        self.assertNotIn('OwnerId',result['answer'])
        self.assertNotIn('CreatedOn',result['answer'])
        self.executor.execute.assert_not_called()

    def test_record_status_is_not_a_concept_definition(self):
        from app.services.question_router import get_question_router, QuestionRoute
        self.assertNotEqual(get_question_router().classify('وضعیت این تیکت چیه؟',allow_data_lookup=False).route,QuestionRoute.DEFINITION)
        _, result, _ = self.ask(question='وضعیت این تیکت چیه؟')
        self.assertEqual(result['meta'].get('reason'),'reference_missing')
        self.executor.execute.assert_not_called()

    def test_reply_without_reference_clarifies_without_generation(self):
        for stream in (False,True):
            _, result, _ = self.ask(stream=stream, question='جوابش چی داده شده؟')
            self.assertEqual(result['kind'],'clarification')
            self.assertEqual(result['meta'].get('reason'),'reference_missing')
            self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.wire,[])
        self.executor.execute.assert_not_called()

    def test_latest_commits_id_and_followup_rechecks_access_then_reports_unknown_source(self):
        for stream in (False,True):
            origin = str(uuid4())
            _, first, _ = self.ask(stream=stream, question='آخرین تیکت',request_id=origin)
            sid = first['session_id']
            record = self.service._sessions.get_conversation_context(sid)['last_record']
            self.assertEqual(record['entity'],'incident')
            self.assertEqual(record['source_request_id'],origin)
            self.assertEqual(record['id'],first['table']['rows'][0]['incident_id'])
            self.executor.reset_mock()
            with patch.object(catalog,'require_pilot_data_access',return_value=None) as access:
                _, result, events = self.ask(stream=stream,question='جوابش چی داده شده؟',session_id=sid)
            access.assert_called()
            self.assertEqual(result['meta'].get('reason'),'reply_source_unverified')
            self.assertEqual(result['meta'].get('reference_request_id'),origin)
            self.assertEqual(result['meta'].get('reference_entity'),'incident')
            self.assertFalse(result['meta']['query_executed'])
            self.assertIsNone(result['table'])
            text = ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
            self.assertIn('تأیید نشده',text)
            self.assertNotIn('هیچ پاسخی ثبت نشده',text)
            self.executor.execute.assert_not_called()
        self.assertEqual(self.wire,[])

    def test_followup_cannot_use_disabled_source_or_history_as_identity(self):
        _, first, _ = self.ask(question='آخرین تیکت')
        snapshot = catalog.get_active_sources()
        limited = replace(snapshot,sources=catalog._freeze({k:v for k,v in snapshot.sources.items() if k!='incident'}))
        self.executor.reset_mock()
        with patch.object(catalog,'get_active_sources',return_value=limited):
            _, result, _ = self.ask(question='جوابش چی داده شده؟',session_id=first['session_id'])
        self.assertEqual(result['meta'].get('reason'),'reference_not_authorized')
        self.executor.execute.assert_not_called()
        self.assertEqual(self.wire,[])

    def test_sessions_keep_distinct_structured_references_and_no_text_history_fallback(self):
        _, first, _ = self.ask(question='آخرین تیکت')
        _, greeting, _ = self.ask(question='سلام')
        self.service._sessions.append(greeting['session_id'],'assistant','SYNTHETIC_TICKET_19; id='+str(UUID(int=999)))
        _, other, _ = self.ask(question='جوابش چی داده شده؟',session_id=greeting['session_id'])
        self.assertNotEqual(first['session_id'],other['session_id'])
        self.assertEqual(other['meta'].get('reason'),'reference_missing')
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = [pool.submit(self.ask,stream=s,question='جوابش چی داده شده؟',session_id=first['session_id'] if s else other['session_id']) for s in (False,True)]
            values = [f.result(timeout=10)[1] for f in answers]
        self.assertEqual([v['meta'].get('reason') for v in values],['reference_missing','reply_source_unverified'])

    def test_late_completion_cannot_replace_newer_record_reference(self):
        _, start, _ = self.ask(question='آخرین تیکت')
        sid = start['session_id']
        entered, release, lock = Event(), Event(), Lock()
        calls = [0]
        ids = [str(UUID(int=101)),str(UUID(int=202))]
        def execute(sql, params=None):
            with lock:
                index=calls[0]; calls[0]+=1
            result=self.execute_fixture(sql,params)
            result.rows[0]['incident_id']=ids[index]
            if index==0:
                entered.set()
                if not release.wait(5): raise AssertionError('Fixture synchronization timeout')
            return result
        self.executor.execute.side_effect=execute
        with ThreadPoolExecutor(max_workers=2) as pool:
            slow=pool.submit(self.ask,question='آخرین تیکت',session_id=sid)
            self.assertTrue(entered.wait(5))
            _, newer, _=self.ask(stream=True,question='آخرین تیکت',session_id=sid)
            release.set()
            _, older, _=slow.result(timeout=10)
        record=self.service._sessions.get_conversation_context(sid)['last_record']
        self.assertEqual(record['id'],ids[1])
        self.assertEqual(older['meta'].get('context_status'),'rejected_stale')
        self.assertEqual(newer['meta'].get('context_status'),'committed')

    def test_single_record_formatter_never_hides_other_returned_rows(self):
        self.forced_answer_type='single_record'
        self.override_query='SELECT TOP 3 IncidentId, TicketNumber, Title FROM dbo.Incident ORDER BY IncidentId'
        for stream in (False,True):
            _, result, events=self.ask(stream=stream,question='تیکت‌ها را با عنوان فهرست کن')
            text=''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']
            self.assertEqual(len(result['table']['rows']),3)
            self.assertEqual(result['meta']['row_count'],3)
            for row in result['table']['rows']: self.assertIn(row['Title'],text)
            self.assertEqual(result['meta'].get('response_row_count'),3)

    def test_other_user_cannot_consume_reference_or_session(self):
        from types import SimpleNamespace
        from app.core.auth import get_authorized_principal
        _, first, _=self.ask(question='آخرین تیکت')
        self.executor.reset_mock()
        self.app.dependency_overrides[get_authorized_principal]=lambda:SimpleNamespace(
            user_id='other',organization_id='fixture',sql_grant=object(),week_start=5,
            pair_key=lambda:'fixture:other')
        for stream in (False,True):
            code, _, _=self.ask(stream=stream,question='جوابش چی داده شده؟',session_id=first['session_id'])
            # Existing _resolve_ids intentionally hides a foreign session's
            # existence with 404 rather than revealing it with 403.
            self.assertEqual(code,404)
        _, other, _=self.ask(question='جوابش چی داده شده؟')
        self.assertEqual(other['meta']['reason'],'reference_missing')
        self.executor.execute.assert_not_called()

    def test_permission_loss_stops_followup_before_model_and_sql(self):
        _, first, _=self.ask(question='آخرین تیکت')
        self.executor.reset_mock()
        with patch.object(catalog,'require_pilot_data_access',side_effect=catalog.SqlAccessDenied('synthetic')):
            _, result, _=self.ask(question='جوابش چی داده شده؟',session_id=first['session_id'])
        self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(result['meta']['status'],'pipeline_failed')
        self.executor.execute.assert_not_called()
        self.assertEqual(self.wire,[])

    def test_prefix_repair_preserves_snapshot_model_and_mandatory_predicate(self):
        from app.sql_agent.executor import ExecutionResult
        query="SELECT TOP 20 Name, StatusCode FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name LIKE N'پ%' ORDER BY OpportunityId"
        self.override_query=query
        count=[0]
        def execute(sql,params=None):
            count[0]+=1
            return ExecutionResult(False,[],[],False,'synthetic',0) if count[0]==1 else self.execute_fixture(sql,params)
        self.executor.execute.side_effect=execute
        with patch.object(self.agent,'_validate_batch',wraps=self.agent._validate_batch) as checks:
            _, result, _=self.ask('ModelB:1',question='فرصت‌های باز که نامشان با پ شروع می‌شود')
        self.assertEqual(result['meta']['status'],'done')
        self.assertEqual({r['Name'] for r in result['table']['rows']},{'پگاه','پارس'})
        self.assertEqual([p['model'] for p in self.wire],['ModelB:1','ModelB:1'])
        for payload in self.wire: self.assertIn("Name LIKE N'پ%'",payload['messages'][0]['content'])
        self.assertIs(checks.call_args_list[0].kwargs['snapshot'],checks.call_args_list[1].kwargs['snapshot'])
        self.assertEqual(checks.call_args_list[0].kwargs['question_contract'],checks.call_args_list[1].kwargs['question_contract'])

    def test_trace_never_contains_literal_record_id_or_alias_data(self):
        from app.sql_agent.trace import sql_shape
        shape=sql_shape("SELECT TOP 1 Title AS PRIVATE_ALIAS FROM dbo.Incident WHERE IncidentId='PRIVATE_GUID' AND Title=N'PRIVATE_LITERAL'",catalog.get_active_sources())
        text=json.dumps(shape)
        for marker in ('PRIVATE_ALIAS','PRIVATE_GUID','PRIVATE_LITERAL'):
            self.assertNotIn(marker,text)
        self.assertIn('sql_redacted',shape)

    def test_model_alias_cannot_promote_a_customer_id_into_ticket_reference(self):
        from app.sql_agent.executor import ExecutionResult
        self.override_query='SELECT TOP 1 CustomerId AS IncidentId FROM dbo.Incident ORDER BY IncidentId'
        self.executor.execute.side_effect=None
        self.executor.execute.return_value=ExecutionResult(True,['IncidentId'],[{'IncidentId':str(UUID(int=555))}],False,'',0)
        _, result, _=self.ask(question='ستون CustomerId تیکت را نشان بده')
        self.assertEqual(result['meta']['status'],'done')
        context=self.service._sessions.get_conversation_context(result['session_id'])
        self.assertIsNone(context['last_record'])

    def test_duplicate_output_name_cannot_prove_record_identity(self):
        from app.sql_agent.executor import ExecutionResult
        self.override_query='SELECT TOP 1 IncidentId, CustomerId AS IncidentId FROM dbo.Incident ORDER BY IncidentId'
        self.executor.execute.side_effect=None
        self.executor.execute.return_value=ExecutionResult(True,['IncidentId','IncidentId'],[{'IncidentId':str(UUID(int=555))}],False,'',0)
        _, result, _=self.ask(question='ستون CustomerId تیکت را نشان بده')
        self.assertEqual(result['meta']['status'],'done')
        self.assertIsNone(self.service._sessions.get_conversation_context(result['session_id'])['last_record'])

    def test_inactive_prefix_column_is_never_sent_to_generation(self):
        snapshot=catalog.get_active_sources()
        specs={k:dict(v) for k,v in snapshot.sources.items()}
        specs['opportunity']['columns']=tuple(c for c in specs['opportunity']['columns'] if c!='Name')
        limited=replace(snapshot,sources=catalog._freeze(specs))
        with patch.object(catalog,'get_active_sources',return_value=limited):
            _, result, _=self.ask(question='فرصت‌های باز که نامشان با پ شروع می‌شود')
        self.assertFalse(result['meta']['query_executed'])
        self.assertEqual(self.wire,[])
        self.executor.execute.assert_not_called()

    def test_prefix_condition_cannot_be_dropped_weakened_or_transliterated(self):
        base='SELECT TOP 20 Name, StatusCode FROM dbo.OpportunityBase WHERE StatusCode IN (1,2)'
        for suffix in (''," AND Name LIKE N'%پ%'"," AND Name LIKE 'P%'"," OR Name LIKE N'پ%'"):
            self.override_query=base+suffix+' ORDER BY OpportunityId'
            self.executor.reset_mock()
            _, result, _=self.ask(question='فرصت‌های باز که نامشان با پ شروع می‌شود')
            self.assertEqual(result['meta']['status'],'validation_rejected')
            self.executor.execute.assert_not_called()
        self.override_query=base+" AND Name LIKE N'پ%' ORDER BY OpportunityId"
        for stream in (False,True):
            _, result, _=self.ask(stream=stream,question='فرصت‌های باز که نامشان با پ شروع می‌شود')
            self.assertEqual(result['meta']['status'],'done')
            self.assertEqual({r['Name'] for r in result['table']['rows']},{'پگاه','پارس'})
            system=self.wire[-1]['messages'][0]['content']
            self.assertIn("Name LIKE N'پ%'",system)

    def test_date_contract_keeps_guard_and_half_open_boundaries(self):
        from app.services.timefilter import text_range,ui_range,TEHRAN
        today=date(2026,9,2)
        self.assertEqual(str(TEHRAN),'Asia/Tehran')
        self.assertEqual((text_range('۳۰ روز اخیر',today).start,text_range('۳۰ روز اخیر',today).end),(date(2026,8,4),date(2026,9,3)))
        self.assertEqual((ui_range('30d',today).start,ui_range('30d',today).end),(date(2026,8,3),date(2026,9,3)))
        for stream in (False,True):
            _, result, _=self.ask(stream=stream,question='تعداد تیکت‌های این هفته')
            self.assertEqual(result['meta']['reason'],'date_configuration_unverified')
        self.executor.execute.assert_not_called()


if __name__=='__main__': unittest.main(verbosity=2)
