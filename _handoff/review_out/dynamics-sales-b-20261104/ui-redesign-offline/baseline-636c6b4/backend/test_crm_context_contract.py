"""Real endpoints/router/validator; forbidden inference and synthetic SQLite only."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crm_dispatch_contract as dispatch
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import UUID, uuid4
from app.sql_agent.trace import fingerprint
import json
import sqlite3
import sqlglot
import unittest


class CrmContextContract(unittest.TestCase):
    ask = dispatch.CrmDispatchContract.ask

    def setUp(self):
        dispatch.CrmDispatchContract.setUp(self)
        self.allow_provider = False
        self.duplicate_customer = False
        self.customer_absent = False
        self.delayed = None

    def transport(self, request):
        if request.method == 'POST' and not self.allow_provider:
            self.wire.append(json.loads(request.content))
            raise AssertionError('Inference forbidden on deterministic route')
        return dispatch.CrmDispatchContract.transport(self, request)

    def execute_fixture(self, sql, params=None):
        self.observed.append((sql,list(params or [])))
        if self.delayed and 'CustomerId' in sql:
            entered, release = self.delayed
            entered.set()
            if not release.wait(5): raise AssertionError('Fixture deadline')
        if self.sql_failure: return ExecutionResult(False,[],[],False,'PRIVATE_ERROR',0)
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            for spec in self.fixture_sources.values():
                db.execute('CREATE TABLE dbo."'+spec['physical_name']+'" ('+','.join('"'+c+'"' for c in spec['columns'])+')')
            def insert(source, values):
                db.execute('INSERT INTO dbo."'+source+'" ('+','.join(values)+') VALUES ('+','.join('?' for _ in values)+')',list(values.values()))
            account, contact = str(UUID(int=101)),str(UUID(int=201))
            if not self.customer_absent:
                insert('Account',dict(AccountId=account,Name='ساتین'))
                insert('Contact',dict(ContactId=contact,FullName=getattr(self,'fixture_contact_literal','نظری')))
                if self.duplicate_customer: insert('Contact',dict(ContactId=str(UUID(int=202)),FullName='ساتین'))
            for i in range(4):
                insert('Incident',dict(IncidentId=str(UUID(int=1001+i)),TicketNumber='SYNTHETIC_'+str(i),
                    Title='SYNTHETIC_TITLE_'+str(i),Description='SYNTHETIC_DESCRIPTION_'+str(i),
                    CreatedOn='2026-09-0'+str(i+1)+'T12:00:00',StateCode=0,StatusCode=1,PriorityCode=2,
                    CustomerId=account if i<2 else contact,CustomerIdType=1 if i<2 else 2))
            cursor = db.execute(sqlglot.parse_one(sql,read='tsql').sql(dialect='sqlite'),params or [])
            columns = [c[0] for c in cursor.description]
            rows = [dict(zip(columns,row)) for row in cursor.fetchall()]
            return ExecutionResult(True,columns,rows,False,'',1)

    def customer_snapshot(self):
        # Synthetic approval only. Production catalog relationships stay disabled.
        original = catalog.get_active_sources()
        edges = [dict(r,pilot_enabled=True) for r in catalog.load_catalog()['relationships']
                 if r['name'] in ('incident_customer_account','incident_customer_contact')]
        return replace(original,relationships=tuple(edges))

    def text(self,result,events,stream):
        return ''.join(e['content'] for e in events if e['type']=='token') if stream else result['answer']

    def assert_no_model(self):
        self.assertEqual(self.wire,[])

    def test_social_and_definition_are_no_data_no_model(self):
        for stream in (False,True):
            for q in ('سلام','خوبی؟','درود!','حالت چطوره؟','حال شما چطور است؟','سلام خوبی؟',
                      'اینسیدنت چیه؟','چه کارهایی می‌تونی بکنی؟'):
                _,r,e = self.ask(question=q,stream=stream)
                self.assertEqual(r['meta']['status'],'done')
                self.assertFalse(r['meta']['query_executed'])
                self.assertTrue(self.text(r,e,stream))
                self.assertEqual(r['provider'],'system')
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,0))
                if r['meta'].get('category')=='wellbeing':
                    self.assertIn('آماده',self.text(r,e,stream))
        self.assert_no_model()
        self.executor.execute.assert_not_called()

    def test_disabled_customer_relations_block_before_lookup_and_inference(self):
        for stream in (False,True):
            for q in ('آخرین تیکت ساتین','آخرین تیکت آقای نظری چی بوده','سلام، آخرین تیکت ساتین را بگو'):
                _,r,_ = self.ask(question=q,stream=stream)
                self.assertEqual(r['meta'].get('reason'),'customer_relationship_unverified')
                self.assertFalse(r['meta']['query_executed'])
                self.assertIsNone(r['table'])
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,0))
        self.assert_no_model()
        self.executor.execute.assert_not_called()

    def test_verified_customer_latest_binds_id_type_and_never_guesses_contact(self):
        snapshot = self.customer_snapshot()
        for stream in (False,True):
            for q,expected,ctype in [('آخرین تیکت ساتین',1002,1),('اخرین تیکت آقای نظري چي بوده',1004,2),
                                     ('سلام، آخرین تیکت ساتین را بگو',1002,1)]:
                self.observed.clear()
                # This identity-binding test uses the exact original literal;
                # spelling aliases are no longer invented by the resolver.
                if ctype==2:self.fixture_contact_literal=q.split()[3]
                with patch.object(catalog,'get_active_sources',return_value=snapshot):
                    _,r,e = self.ask(question=q,stream=stream)
                self.assertEqual(r['meta']['template_id'],'INCIDENT_LATEST_ENTITY_SQL')
                self.assertEqual(r['meta']['status'],'done',r)
                self.assertEqual(len(r['table']['rows']),1)
                self.assertEqual(r['table']['rows'][0]['incident_id'],str(UUID(int=expected)))
                sql,params = self.observed[-1]
                self.assertIn('CustomerId',sql); self.assertIn('CustomerIdType',sql)
                self.assertIn('CreatedOn DESC',sql.replace('[','').replace(']',''))
                self.assertEqual(params,[str(UUID(int=101 if ctype==1 else 201)),ctype])
                self.assertEqual(len(self.observed),3)  # Account + Contact + bounded ticket.
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,3))
                self.assertIn('مشتری',self.text(r,e,stream))
        self.assert_no_model()

    def test_customer_ambiguity_none_and_read_error_never_drop_filter(self):
        snapshot = self.customer_snapshot()
        for stream in (False,True):
            for attribute,reason in [('duplicate_customer','customer_ambiguous'),('customer_absent','customer_not_found'),
                                     ('sql_failure','structured_execution_failed')]:
                setattr(self,attribute,True)
                self.observed.clear()
                with patch.object(catalog,'get_active_sources',return_value=snapshot):
                    _,r,_ = self.ask(question='آخرین تیکت ساتین',stream=stream)
                self.assertEqual(r['meta'].get('reason'),reason)
                self.assertTrue(all('FROM dbo.Incident' not in s.replace('[','').replace(']','') for s,p in self.observed))
                self.assertIsNone(r['table'])
                setattr(self,attribute,False)
        self.assert_no_model()

    def test_explain_manager_status_sequence_preserves_same_reference(self):
        for stream in (False,True):
            snapshot = self.customer_snapshot()
            with patch.object(catalog,'get_active_sources',return_value=snapshot):
                _,first,_ = self.ask(question='آخرین تیکت ساتین',stream=stream)
                sid = first['session_id']
                origin = first['meta']['request_id']
                self.executor.reset_mock()
                _,r,e = self.ask(question='توضیح بده',session_id=sid,stream=stream)
                self.assertEqual(r['meta']['response_source'],'record_context')
                self.assertEqual(r['meta']['reference_request_id'],origin)
                text = self.text(r,e,stream)
                self.assertIn('SYNTHETIC_TITLE_1',text)
                self.assertIn('SYNTHETIC_DESCRIPTION_1',text)
                self.assertNotIn('SYNTHETIC_TITLE_3',text)
                self.executor.execute.assert_not_called()
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,0))
                _,r,e = self.ask(question='مدیرش چه کسی بوده',session_id=sid,stream=stream)
                self.assertEqual(r['meta']['reason'],'manager_ambiguous')
                self.assertIn('مدیر مشتری',self.text(r,e,stream))
                self.executor.execute.assert_not_called()
                _,r,e = self.ask(question='وضعیتش چیست؟',session_id=sid,stream=stream)
                self.assertEqual(r['meta']['status'],'done')
                self.assertEqual(r['meta']['reference_request_id'],origin)
                # One bound record read + one same-environment StatusCode metadata
                # read; this fixture has no StringMap rows, so fallback is honest.
                self.assertEqual(self.executor.execute.call_count,2)
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,2))
                self.assertEqual(self.observed[-2][1],[str(UUID(int=1002))])
                self.assertEqual(self.observed[-1][1],[112,'statuscode',1065])
                self.assertIn('StateCode',self.text(r,e,stream))
                self.assertIn('StatusCode',self.text(r,e,stream))
                self.assertIn('برچسب',self.text(r,e,stream))  # StatusCode metadata unverified.
                self.assertEqual(self.service._sessions.get_conversation_context(sid)['last_record']['id'],str(UUID(int=1002)))
        self.assert_no_model()

    def test_fresh_anaphora_clarifies_without_records_or_model(self):
        for stream in (False,True):
            for q in ('توضیح بده','مدیرش چه کسی بوده','وضعیتش چیست؟','شرحش بده'):
                _,r,_ = self.ask(question=q,stream=stream)
                self.assertEqual(r['meta'].get('reason'),'reference_missing')
        self.executor.execute.assert_not_called()
        self.assert_no_model()

    def test_context_reauthorizes_columns_and_retains_reference_after_missing_field(self):
        _,first,_ = self.ask(question='آخرین تیکت')
        sid = first['session_id']
        original = catalog.get_active_sources()
        spec = dict(original.sources['incident'])
        spec['columns'] = tuple(c for c in spec['columns'] if c not in ('Description','StateCode','StatusCode'))
        limited = replace(original,sources={**original.sources,'incident':spec})
        self.executor.reset_mock()
        with patch.object(catalog,'get_active_sources',return_value=limited):
            _,r,_ = self.ask(question='توضیح بده',session_id=sid)
            self.assertNotIn('SYNTHETIC_DESCRIPTION',r['answer'])
            _,r,_ = self.ask(question='وضعیتش چیست؟',session_id=sid)
            self.assertEqual(r['meta']['reason'],'reference_field_not_active')
        self.executor.execute.assert_not_called()
        self.assertEqual(self.service._sessions.get_conversation_context(sid)['last_record']['id'],str(UUID(int=1004)))
        with patch.object(catalog,'require_pilot_data_access',side_effect=catalog.SqlAccessDenied('DENIED')):
            _,r,_ = self.ask(question='توضیح بده',session_id=sid)
        self.assertNotIn('SYNTHETIC_TITLE',r['answer'])
        self.assert_no_model()

    def test_context_does_not_create_missing_description_or_owner_meaning(self):
        _,first,_ = self.ask(question='آخرین تیکت')
        context = self.service._sessions.get_conversation_context(first['session_id'])
        context['last_record']['fields'].pop('Description',None)
        _,r,_ = self.ask(question='توضیح بده',session_id=first['session_id'])
        self.assertIn('شرح مسئله در نتیجهٔ مرجع موجود نیست',r['answer'])
        self.assertNotIn('مسئول:',r['answer'])
        self.assert_no_model()

    def test_concurrent_sessions_and_late_turn_do_not_replace_reference(self):
        snapshot = self.customer_snapshot()
        with patch.object(catalog,'get_active_sources',return_value=snapshot):
            with ThreadPoolExecutor(max_workers=2) as pool:
                a,b = list(pool.map(lambda q:self.ask(question=q),['آخرین تیکت ساتین','آخرین تیکت نظری']))
            for response in (a[1],b[1]):
                self.assertEqual((response['meta']['llm_calls'],response['meta']['data_reads']),(0,3))
            for first,expected in ((a[1],1002),(b[1],1004)):
                _,r,_ = self.ask(question='توضیح بده',session_id=first['session_id'])
                self.assertEqual(r['meta']['reference_hash'],fingerprint(str(UUID(int=expected))))
        # Existing turn-version guard must also protect cached fields.
        store = self.service._sessions
        sid = a[1]['session_id']
        old = store.begin_turn(sid)
        store.begin_turn(sid)
        result = self.service._commit_conversation_context(sid,dispatch.model_contract.SimpleNamespace(
            meta={'query_executed':True,'status':'done','intent':'DATA','entity':'incident','request_id':str(uuid4()),'source_type':'prepared_sql'},
            table={'rows':[{'incident_id':str(UUID(int=1004)),'title':'STALE'}]}),old,source_snapshot=snapshot)
        self.assertEqual(result,'rejected_stale')
        self.assertEqual(store.get_conversation_context(sid)['last_record']['id'],str(UUID(int=1002)))
        self.assert_no_model()

    def test_extra_customer_conditions_cannot_escape_into_unbound_generation(self):
        self.allow_provider = True
        self.override_query = 'SELECT TOP 1 IncidentId, TicketNumber, Title FROM dbo.Incident ORDER BY CreatedOn DESC, TicketNumber DESC'
        for q,reason in (('آخرین تیکت ساتین با اولویت بالا','role_ambiguous'),
                         ('آخرین تیکت نظری که عنوانش با پ شروع می‌شود','role_ambiguous')):
            with patch.object(self.agent,'answer',wraps=self.agent.answer) as called:
                _,r,_ = self.ask(question=q)
                called.assert_not_called()
                self.assertEqual(r['meta'].get('reason'),reason)
                self.assertNotEqual(r['meta'].get('template_id'),'INCIDENT_LATEST_ENTITY_SQL')
        self.assert_no_model()
        self.executor.execute.assert_not_called()

    def test_supported_unmatched_noncustomer_request_keeps_full_text_for_agent(self):
        self.allow_provider = True
        for q in ('آخرین تیکت با اولویت بالا','تیکت‌ها را با عنوان فهرست کن'):
            with patch.object(self.agent,'answer',wraps=self.agent.answer) as called:
                _,r,_ = self.ask(question=q)
                called.assert_called_once()
                self.assertEqual(called.call_args.args[0],q)
                self.assertEqual(r['meta']['route'],'SQL_AGENT')

    def test_unverified_or_incomplete_edge_never_starts_partial_lookup(self):
        snapshot = self.customer_snapshot()
        edges = [dict(e) for e in snapshot.relationships]
        edges[1]['polymorphic'] = None
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,relationships=tuple(edges))):
            _,r,_ = self.ask(question='آخرین تیکت ساتین')
        self.assertEqual(r['meta']['reason'],'customer_relationship_unverified')
        self.executor.execute.assert_not_called()
        self.assert_no_model()

    def test_followup_qualifiers_and_historical_owner_are_not_silently_dropped(self):
        for stream in (False,True):
            _,first,_ = self.ask(question='آخرین تیکت',stream=stream)
            self.executor.reset_mock()
            for q in ('وضعیت این تیکت برای ماه قبل چیست؟','مسئولش چه کسی بوده','مدیرش در سال قبل کی بوده'):
                _,r,_ = self.ask(question=q,session_id=first['session_id'],stream=stream)
                self.assertEqual(r['meta']['reason'],'reference_field_unresolved')
                self.assertNotEqual(r['meta']['status'],'done')
                self.executor.execute.assert_not_called()
        self.assert_no_model()

    def test_status_read_failure_does_not_fall_back_to_cached_state_or_append_success(self):
        for stream in (False,True):
            _,first,_ = self.ask(question='آخرین تیکت',stream=stream)
            sid = first['session_id']
            before = list(self.service._sessions.get(sid))
            self.sql_failure = True
            _,r,e = self.ask(question='وضعیتش چیست؟',session_id=sid,stream=stream)
            self.sql_failure = None
            self.assertEqual(r['meta']['status'],'execution_failed')
            self.assertFalse(r['meta']['query_executed'])
            self.assertNotIn('PRIVATE_ERROR',self.text(r,e,stream))
            self.assertIsNone(r['table'])
            self.assertEqual(self.service._sessions.get(sid),before)
        self.assert_no_model()

    def test_current_owner_does_not_guess_user_team_or_historical_manager(self):
        _,first,_ = self.ask(question='آخرین تیکت')
        _,r,_ = self.ask(question='مسئولش کی است؟',session_id=first['session_id'])
        self.assertEqual(r['meta']['template_id'],'INCIDENT_REFERENCE_OWNER')
        self.assertIn('کاربر یا تیم',r['answer'])
        self.assertIn('تاریخی',r['answer'])
        self.assertEqual(self.observed[-1][1],[str(UUID(int=1004))])
        self.assert_no_model()

    def test_measured_model_and_executor_calls_include_repair_without_cross_request_state(self):
        self.allow_provider = True
        query = 'SELECT TOP 2 IncidentId, TicketNumber, Title FROM dbo.Incident ORDER BY IncidentId'
        self.override_query = self.repair_query = query
        original = self.execute_fixture
        attempts = [0]
        def fail_once(sql,params=None):
            attempts[0] += 1
            if attempts[0]==1:
                return ExecutionResult(False,[],[],False,'SYNTHETIC_FAILURE',0)
            return original(sql,params)
        self.executor.execute.side_effect = fail_once
        _,r,_ = self.ask(question='تیکت‌ها را با عنوان فهرست کن')
        self.assertEqual(r['meta']['status'],'done')
        self.assertEqual(len(self.wire),2)
        self.assertEqual(self.executor.execute.call_count,2)
        self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(2,2))
        _,r,_ = self.ask(question='سلام')
        self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,0))


if __name__ == '__main__': unittest.main(verbosity=2)
