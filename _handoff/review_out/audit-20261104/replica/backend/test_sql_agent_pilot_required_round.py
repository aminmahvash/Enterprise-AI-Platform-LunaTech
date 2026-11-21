"""Three required cases: exact ticket fields and no ungrounded company answer."""
import unittest
import test_sql_agent_finding_a  # Offline boundary before application imports.
import test_crm_context_contract as context
from app.sql_agent.executor import ExecutionResult
from app.services.question_router import get_question_router, QuestionRoute
import sqlite3
import sqlglot
from uuid import UUID
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch


class RequiredPilotRound(unittest.TestCase):
    setUp = context.CrmContextContract.setUp
    ask = context.CrmContextContract.ask
    transport = context.CrmContextContract.transport

    def execute_fixture(self, sql, params=None):
        self.observed.append((sql,list(params or [])))
        if self.sql_failure:return ExecutionResult(False,[],[],False,'SYNTHETIC_READ_FAILURE',1)
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            for spec in self.fixture_sources.values():
                db.execute('CREATE TABLE dbo."'+spec['physical_name']+'" ('+','.join('"'+c+'"' for c in spec['columns'])+')')
            def insert(source, values):
                db.execute('INSERT INTO dbo."'+source+'" ('+','.join(values)+') VALUES ('+','.join('?' for _ in values)+')',list(values.values()))
            for i in range(2 if getattr(self,'duplicate_ticket',False) else 1):
                insert('Incident',dict(IncidentId=str(UUID(int=1001+i)),TicketNumber=getattr(self,'ticket_literal','TKT-0001'),
                    StateCode=0,StatusCode=1,OwnerId=str(UUID(int=2001)),OwnerIdName='مخاطب نمونه'))
            insert('StringMapBase',dict(StringMapId=str(UUID(int=3001)),ObjectTypeCode=112,
                AttributeName='statuscode',AttributeValue=1,Value='در حال بررسی نمونه',LangId=1065))
            cur=db.execute(sqlglot.parse_one(sql,read='tsql').sql(dialect='sqlite'),params or [])
            columns=[c[0] for c in cur.description]
            return ExecutionResult(True,columns,[dict(zip(columns,row)) for row in cur.fetchall()],False,'',1)

    def visible(self, q, stream):
        _,r,e=self.ask(question=q,stream=stream)
        answer=''.join(x['content'] for x in e if x['type']=='token') if stream else r['answer']
        return r,answer,e

    def test_core4_status_and_core5_owner_are_bound_to_the_exact_ticket(self):
        for field,expected,reads in (('وضعیت','در حال بررسی نمونه',2),('مالک','مخاطب نمونه',1)):
            for stream in (False,True):
                with self.subTest(field=field,stream=stream):
                    self.executor.reset_mock();self.observed.clear();self.wire.clear()
                    r,answer,e=self.visible(field+' تیکت TKT-0001 چیست؟',stream)
                    self.assertEqual(r['meta']['status'],'done')
                    self.assertTrue(r['meta']['query_executed'])
                    self.assertIn(expected,answer)
                    self.assertEqual(r['table']['rows'][0]['TicketNumber'],'TKT-0001')
                    self.assertEqual(self.observed[0][1],['TKT-0001'])
                    self.assertIn('TicketNumber',self.observed[0][0])
                    self.assertEqual(self.executor.execute.call_count,reads)
                    self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,reads))
                    self.assertEqual(self.wire,[])
                    last=self.service._sessions.get(r['session_id'])[-1]
                    self.assertEqual(last['content'],answer);self.assertEqual(last['meta']['status'],'done')
                    if e:self.assertEqual(e[-1]['status'],'done')

    def test_unknown_ticket_is_a_successful_empty_read_not_an_unrelated_record(self):
        for field in ('وضعیت','مالک'):
            for stream in (False,True):
                with self.subTest(field=field,stream=stream):
                    self.executor.reset_mock();self.wire.clear()
                    r,answer,e=self.visible(field+' تیکت TKT-0002 چیست؟',stream)
                    self.assertEqual(r['meta']['status'],'done')
                    self.assertTrue(r['meta']['query_executed'])
                    self.assertEqual(r['table']['rows'],[])
                    self.assertIn('یافت نشد',answer)
                    self.assertEqual(self.executor.execute.call_count,1);self.assertEqual(self.wire,[])

    def test_duplicate_business_key_requires_clarification_without_publishing_a_record(self):
        self.duplicate_ticket=True
        for stream in (False,True):
            r,answer,e=self.visible('مالک تیکت TKT-0001 کیست؟',stream)
            self.assertEqual(r['meta']['status'],'clarify')
            self.assertEqual(r['meta']['reason'],'ticket_number_ambiguous')
            self.assertFalse((r.get('table') or {}).get('rows'))
            self.assertNotIn('مخاطب نمونه',answer);self.assertEqual(self.wire,[])
            self.assertEqual(r['meta']['data_reads'],1)
            if e:self.assertEqual(e[-1]['status'],'clarify')

    def test_original_business_literal_is_not_normalized_into_another_identifier(self):
        self.ticket_literal='tkt-0001'
        r,_,_=self.visible('وضعیت تیکت tkt-0001 چیست؟',False)
        self.assertEqual(r['meta']['status'],'done')
        self.assertEqual(self.observed[0][1],['tkt-0001'])

    def test_extra_constraints_and_write_intents_cannot_enter_the_ticket_field_template(self):
        for q in ('وضعیت تیکت TKT-0001 دیروز چیست؟','مالک تیکت TKT-0001 در ماه قبل کیست؟',
                  'تیکت TKT-0001 را حذف کن','رمز مالک تیکت TKT-0001 را بده'):
            with self.subTest(question=q):
                self.executor.reset_mock();self.wire.clear()
                r,_,_=self.visible(q,False)
                self.assertIn(r['meta']['status'],('clarify','unsupported'))
                self.executor.execute.assert_not_called();self.assertEqual(self.wire,[])

    def test_execution_failure_is_not_success_or_empty(self):
        self.sql_failure=True
        for stream in (False,True):
            r,_,e=self.visible('وضعیت تیکت TKT-0001 چیست؟',stream)
            self.assertEqual(r['meta']['status'],'execution_failed')
            self.assertFalse((r.get('table') or {}).get('rows'))
            self.assertEqual(self.service._sessions.get(r['session_id']),[])
            if e:self.assertEqual(e[-1]['status'],'execution_failed')

    def test_core16_named_company_email_never_uses_general_model_without_a_read(self):
        self.allow_provider=True
        for stream in (False,True):
            with self.subTest(stream=stream):
                self.executor.reset_mock();self.wire.clear()
                r,_,_=self.visible('ایمیل شرکت نمونه چیست؟',stream)
                self.assertIn(r['meta']['status'],('clarify','unsupported'))
                self.assertEqual((r['meta']['llm_calls'],r['meta']['data_reads']),(0,0))
                self.executor.execute.assert_not_called();self.assertEqual(self.wire,[])
        # Explanatory questions keep their existing non-data route.
        self.assertEqual(get_question_router().classify('ایمیل چیست؟',allow_data_lookup=False).route,QuestionRoute.GENERAL)

    def test_active_ui_date_filter_is_not_dropped_by_an_explicit_ticket(self):
        self.executor.reset_mock();self.wire.clear()
        r=self.client.post('/api/chat',json={'question':'وضعیت تیکت TKT-0001 چیست؟',
            'provider_mode':'local','model':'ModelA:1','date_filter':'7d'}).json()
        self.assertEqual(r['meta']['status'],'clarify')
        self.assertEqual(r['meta']['reason'],'ticket_field_scope_unverified')
        self.executor.execute.assert_not_called();self.assertEqual(self.wire,[])

    def test_parallel_ticket_requests_do_not_share_the_selected_record(self):
        def read(number):return self.visible('مالک تیکت '+number+' کیست؟',False)[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            found,missing=list(pool.map(read,('TKT-0001','TKT-0002')))
        self.assertNotEqual(found['session_id'],missing['session_id'])
        self.assertEqual(found['meta']['status'],'done');self.assertEqual(missing['meta']['status'],'done')
        self.assertEqual(found['table']['rows'][0]['TicketNumber'],'TKT-0001')
        self.assertEqual(missing['table']['rows'],[])
        self.assertEqual(self.wire,[])

    def test_catalog_alias_still_requires_the_authorized_snapshot_before_reading(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                r,_,_=self.visible('وضعیت incident TKT-0001 چیست؟',stream)
                self.assertEqual(r['meta']['status'],'done')
                self.assertEqual(r['table']['rows'][0]['TicketNumber'],'TKT-0001')
                self.assertEqual(r['meta']['llm_calls'],0);self.assertEqual(self.wire,[])

    def test_row_budget_one_cannot_publish_the_first_of_duplicate_business_keys(self):
        self.duplicate_ticket=True
        self.executor.reset_mock();self.wire.clear()
        with patch.object(self.service._settings,'sql_agent_max_rows',1):
            r,_,_=self.visible('مالک تیکت TKT-0001 کیست؟',False)
        self.assertIn(r['meta']['status'],('clarify','unsupported'))
        self.assertFalse((r.get('table') or {}).get('rows'))
        self.executor.execute.assert_not_called();self.assertEqual(self.wire,[])

    def test_exact_ticket_success_and_empty_read_update_the_existing_reference_context(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                _,first,_=self.ask(question='مالک تیکت TKT-0001 کیست؟',stream=stream)
                sid=first['session_id']
                context_state=self.service._sessions.get_conversation_context(sid)
                self.assertEqual((context_state.get('last_record') or {}).get('id'),str(UUID(int=1001)))
                _,status,_=self.ask(question='وضعیتش چیست؟',session_id=sid,stream=stream)
                self.assertEqual(status['meta']['status'],'done')
                self.assertEqual(status['table']['rows'][0]['IncidentId'],str(UUID(int=1001)))
                _,empty,_=self.ask(question='مالک تیکت TKT-0002 کیست؟',session_id=sid,stream=stream)
                self.assertEqual(empty['table']['rows'],[])
                self.assertIsNone(self.service._sessions.get_conversation_context(sid).get('last_record'))
                _,missing,_=self.ask(question='وضعیتش چیست؟',session_id=sid,stream=stream)
                self.assertEqual(missing['meta']['status'],'clarify')
                self.assertEqual(missing['meta']['data_reads'],0);self.assertEqual(self.wire,[])


if __name__=='__main__':unittest.main()
