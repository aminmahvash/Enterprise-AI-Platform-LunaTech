"""Ordered owner failures, synthetic records and actual HTTP/adapter boundary."""
import copy,json,tempfile,unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
import test_incident_natural_catalog as natural
from app.sql_agent.executor import ExecutionResult

class OwnerFollowups(natural.NaturalIncident):
    def test_list_detail_explain_current_second_summary_share_original_list(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکت های باز را لیست کن',stream);ids=self.ids(first);sid=first['session_id']
            for question,expected in [('اولی را توضیح بده',ids[0]),('توضیح بده',ids[0]),
                    ('این تیکت را توضیح بده',ids[0]),('دومی را برایم خلاصه کن',ids[1]),('اولیش را خلاصه کن',ids[0])]:
                self.post.reset_mock()
                reply,_=self.natural_turn(question,stream,sid)
                self.assertEqual(reply['meta']['status'],'done',reply)
                self.assertEqual(self.ids(reply),[expected]);self.post.assert_not_called()
                if 'خلاصه' in question:self.assertIn('خلاصه',reply['answer'])
            self.assertEqual(len(self.service.session_store.get(sid)),12)

    def test_unrecognized_sort_calls_structured_interpreter_then_preserves_open_filter(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);self.post.reset_mock()
            self.post.return_value={'choices':[{'message':{'content':json.dumps(dict(route='SQL',entity='incident',operation='list',
                status='preserve',priority='preserve',sort='priority',reference=None,mode='detail',limit=None))},'finish_reason':'stop'}]}
            reply,_=self.natural_turn('نسبت به اولویت برایم لیست کن',stream,first['session_id'])
            self.assertEqual(reply['meta']['status'],'done',reply);self.post.assert_called_once()
            self.assertEqual(self.ids(reply),['00000000-0000-0000-0000-000000000702',natural.ROW_ID,'00000000-0000-0000-0000-000000000703'])
            payload=self.post.call_args.args[2]
            self.assertIn('LANGUAGE_REQUEST=',payload['messages'][-1]['content'])
            for marker in natural.MARKERS:self.assertNotIn(marker,repr(payload))

    def test_access_creation_guidance_is_public_but_execution_is_not(self):
        guide='من یک مشکلی برایم به وجود آمده می خواهم برای یک فردی دسترسی ایجاد کنم باید چیکار کنم؟'
        for stream in (False,True):
            self.executor.execute.reset_mock();self.post.reset_mock()
            reply,_=self.natural_turn(guide,stream)
            self.assertEqual(reply['meta'].get('route'),'GENERAL_CHAT',reply);self.post.assert_called_once();self.executor.execute.assert_not_called()
            self.post.reset_mock()
            reply,_=self.turn('برای کاربر ساختگی دسترسی ایجاد کن',stream)
            self.assertNotEqual(reply['meta']['status'],'done');self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_unknown_values_never_egress_and_interpreter_cannot_drop_them(self):
        self.post.return_value={'choices':[{'message':{'content':json.dumps(dict(route='SQL',entity='incident',operation='list',
            status='all',priority='all',sort='created',reference=None,mode='detail',limit=10))},'finish_reason':'stop'}]}
        first,_=self.natural_turn('تیکتهای باز');sid=first['session_id'];self.post.reset_mock();self.executor.execute.reset_mock()
        reply,_=self.natural_turn('تیکت های CRM_NAME_SENTINEL را برایم دسته کن',sid=sid)
        self.assertNotEqual(reply['meta']['status'],'done');self.post.assert_called_once();self.executor.execute.assert_not_called()
        wire=repr(self.post.call_args.args[2])
        for marker in (*natural.MARKERS,'CRM_NAME_SENTINEL'):self.assertNotIn(marker,wire)

    def test_unapproved_relationship_and_inactive_entity_have_specific_stops(self):
        from app.sql_agent import catalog
        from app.sql_agent.semantic_catalog import SemanticCatalogStore
        snapshot=replace(catalog.get_active_sources(),access_grant=self.principal.sql_grant)
        with tempfile.TemporaryDirectory(prefix='lunatech-language-') as folder:
            self.service._semantic_catalog_store=SemanticCatalogStore(Path(folder),snapshot)
            self.assertIn('lead',self.service._semantic_catalog_store.apply(snapshot).chat_entities)
            for stream in (False,True):
                for question,reason,text in (('کدام سرنخ ها تبدیل به فرصت شده اند؟','relationship_unsupported','JOIN حدسی'),
                        ('تعداد فاکتورها','entity_unsupported','دسترسی SELECT')):
                    self.post.reset_mock();self.executor.execute.reset_mock()
                    result,_=self.natural_turn(question,stream)
                    self.assertEqual(result['meta'].get('reason'),reason,result)
                    self.assertIn(text,result['answer']);self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_execution_failure_and_unbounded_count_never_fallback_or_become_success(self):
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(False,[],[],False,'RAW_DB_SENTINEL',1)
        for stream in (False,True):
            self.post.reset_mock()
            reply,_=self.turn('تیکتهای باز',stream)
            self.assertNotEqual(reply['meta']['status'],'done');self.post.assert_not_called()
            self.executor.execute.reset_mock()
            reply,_=self.turn('تعداد تیکت ها چند تاست',stream)
            self.assertEqual(reply['meta']['reason'],'full_count_cost_unverified')
            self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_bad_interpretations_cannot_widen_scope_change_entity_or_run_sql(self):
        template=dict(route='SQL',entity='incident',operation='list',status='preserve',priority='preserve',sort='priority',reference=None,mode='detail',limit=None)
        for changes in ({'status':'all'},{'entity':'account'},{'limit':999},{'sql':'DELETE SYNTHETIC'},{'reference':2}):
            with self.subTest(changes=changes):
                first,_=self.natural_turn('تیکتهای باز');self.executor.execute.reset_mock();self.post.reset_mock()
                self.post.return_value={'choices':[{'message':{'content':json.dumps({**template,**changes})},'finish_reason':'stop'}]}
                r,_=self.natural_turn('نسبت به اولویت برایم لیست کن',sid=first['session_id'])
                self.assertNotEqual(r['meta']['status'],'done',r);self.executor.execute.assert_not_called()
                self.post.assert_called_once()

    def test_known_record_value_in_current_general_message_is_not_egressed(self):
        first,_=self.natural_turn('تیکتهای باز');sid=first['session_id']
        title=self.data[0]['Title'];self.post.reset_mock();self.executor.execute.reset_mock()
        r,_=self.turn(title+' را توضیح بده',session=sid)
        self.assertEqual(r['meta']['reason'],'public_record_value_blocked',r)
        self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_interpretation_budget_and_deadline_do_not_authorize_a_late_read(self):
        first,_=self.natural_turn('تیکتهای باز');self.post.reset_mock();self.executor.execute.reset_mock()
        with patch('app.sql_agent.trace.request_remaining',return_value=-1):
            r,_=self.natural_turn('نسبت به اولویت برایم لیست کن',sid=first['session_id'])
        self.assertEqual(r['meta']['status'],'timeout',r)
        self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_shared_request_deadline_is_context_local_under_concurrent_interpretations(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from app.sql_agent.trace import measured_request,request_remaining
        barrier=Barrier(2)
        def probe(seconds):
            with measured_request(str(seconds),budget_seconds=seconds):
                barrier.wait(3)
                return request_remaining(30)>0
        with ThreadPoolExecutor(2) as pool:self.assertEqual(list(pool.map(probe,(-1,100))),[False,True])

    def test_publication_during_interpretation_cannot_refresh_the_request_snapshot(self):
        from app.sql_agent import catalog
        from app.sql_agent.semantic_catalog import SemanticCatalogStore
        snapshot=replace(catalog.get_active_sources(),access_grant=self.principal.sql_grant)
        with tempfile.TemporaryDirectory(prefix='lunatech-interpretation-race-') as folder:
            store=SemanticCatalogStore(Path(folder),snapshot);self.service._semantic_catalog_store=store
            first,_=self.natural_turn('تیکتهای باز');self.executor.execute.reset_mock();self.post.reset_mock()
            def reply(*a,**k):
                self.assertEqual(json.loads(a[2]['messages'][-1]['content'].split('=',1)[1])['semantic_version'],first['meta']['semantic_version'])
                store.publish('synthetic-admin',store.current()['generation'],enabled=False)
                return {'choices':[{'message':{'content':json.dumps(dict(route='SQL',entity='incident',operation='list',status='preserve',
                    priority='preserve',sort='priority',reference=None,mode='detail',limit=None))},'finish_reason':'stop'}]}
            self.post.side_effect=reply
            r,_=self.natural_turn('نسبت به اولویت برایم لیست کن',sid=first['session_id'])
            self.assertNotEqual(r['meta']['status'],'done');self.post.assert_called_once();self.executor.execute.assert_not_called()

    def test_owner_not_found_then_full_name_keeps_the_original_count_and_open_filter(self):
        owner_id='00000000-0000-0000-0000-000000000901'
        def rows(sql,params=None):
            if 'COUNT_BIG' in sql:
                self.assertEqual(params,[owner_id,0]);return ExecutionResult(True,['total_count'],[dict(total_count=3)],False,'',1)
            if params and params[0]=='مالک ساختگی':
                return ExecutionResult(True,['owner_id','name'],[dict(owner_id=owner_id,name='مالک ساختگی')],False,'',1)
            return ExecutionResult(True,[],[],False,'',1)
        self.executor.execute.side_effect=rows
        for stream in (False,True):
            first,_=self.turn('تعداد تیکت های باز مالک نام_ناموجود',stream)
            self.assertEqual(first['meta']['reason'],'owner_not_found',first)
            second,_=self.turn('مالک ساختگی',stream,first['session_id'])
            self.assertEqual(second['meta']['status'],'done',second)
            self.assertEqual(second['table']['rows'],[dict(total_count=3)])
            self.post.assert_not_called()

    def test_clarification_does_not_erase_the_last_valid_list_filter_for_next_followup(self):
        template=dict(route='SQL',entity='incident',operation='list',status='preserve',priority='preserve',sort='priority',reference=None,mode='detail',limit=None)
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.post.return_value={'choices':[{'message':{'content':json.dumps({**template,'route':'CLARIFY'})},'finish_reason':'stop'}]}
            ambiguous,_=self.natural_turn('ابهام_ساختگی',stream,sid)
            self.assertEqual(ambiguous['meta']['status'],'clarify')
            self.post.return_value={'choices':[{'message':{'content':json.dumps(template)},'finish_reason':'stop'}]}
            result,_=self.natural_turn('نسبت به اولویت برایم لیست کن',stream,sid)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(self.ids(result),['00000000-0000-0000-0000-000000000702',natural.ROW_ID,'00000000-0000-0000-0000-000000000703'])

    def test_unknown_span_normalization_sends_only_unknown_token_categories(self):
        first,_=self.natural_turn('تیکتهای باز');self.post.reset_mock();self.executor.execute.reset_mock()
        self.post.return_value={'choices':[{'message':{'content':json.dumps(dict(route='CLARIFY',entity='incident',operation='list',
            status='preserve',priority='preserve',sort='none',reference=None,mode='detail',limit=None))},'finish_reason':'stop'}]}
        result,_=self.natural_turn('ابهام_آزمایشی',sid=first['session_id'])
        self.assertEqual(result['meta']['status'],'clarify');self.executor.execute.assert_not_called();self.post.assert_called_once()
        text=self.post.call_args.args[2]['messages'][-1]['content'];doc=json.loads(text.split('=',1)[1])
        self.assertEqual(doc['unknown_values'],2)
        self.assertEqual(doc['tokens'],[{'kind':'unknown'},{'kind':'unknown'}])
        for value in ('ابهام','آزمایشی',*natural.MARKERS):self.assertNotIn(value,text)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(OwnerFollowups(name) for name in sorted(OwnerFollowups.__dict__) if name.startswith('test_'))

if __name__=='__main__':unittest.main()


