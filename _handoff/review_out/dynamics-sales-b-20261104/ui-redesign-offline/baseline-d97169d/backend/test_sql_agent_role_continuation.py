"""Named role continuations exercise real HTTP, routing and bound SQL offline."""
import json
import unittest
from uuid import UUID
import test_sql_agent_owner_company as fixture
import test_incident_customer_count_contract as data


class RoleContinuation(unittest.TestCase):
    execute=fixture.OwnerCompany.execute
    def setUp(self):
        fixture.OwnerCompany.setUp(self)
        self.principal.auth_source='local_owner_session'
        self.principal.catalog_questions=True
        self.db_fixture.execute('UPDATE dbo.Incident SET OwnerId=?,OwnerIdName=?',
                                (str(UUID(int=301)),'نمونه مالکیت'))
        self.db_fixture.execute('CREATE TABLE dbo.SystemUser (SystemUserId TEXT,FullName TEXT)')
        self.db_fixture.execute('INSERT INTO dbo.SystemUser VALUES (?,?)',(str(UUID(int=301)),'نمونه مالکیت'))

    def turn(self,q,stream=False,session=None):
        body=dict(question=q,provider_mode='local',model='ModelA:1',date_filter='all')
        if session:body['session_id']=session
        r=self.client.post('/api/chat/stream' if stream else '/api/chat',json=body)
        self.assertEqual(r.status_code,200,r.text)
        if not stream:return r.json()
        events=[json.loads(s[6:]) for s in r.text.splitlines() if s.startswith('data: ')]
        self.assertEqual(sum(e['type']=='done' for e in events),1)
        result=next(e for e in events if e['type']=='meta')
        self.assertEqual(events[-1]['status'],result['meta']['status'])
        return result

    def test_customer_choice_continues_the_original_question_and_filters(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                self.calls.clear()
                first=self.turn('تعداد تیکت‌های باز '+data.NAME,stream)
                self.assertEqual(first['meta']['status'],'clarify')
                self.assertIn('مشتری',first['meta'].get('clarification_options',[]))
                self.assertEqual(self.calls,[])
                result=self.turn('مشتری',stream,first['session_id'])
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertEqual(result['table']['rows'],[{'total_count':3}])
                self.assertEqual(len(self.calls),2)
                self.assertEqual(self.calls[0][1],[data.NAME])
                self.assertEqual(self.calls[-1][1],[data.ACCOUNT,1,0])
                self.assertEqual(len(self.service._sessions.get(result['session_id'])),4)
                self.assertFalse(self.service._sessions.get_conversation_context(result['session_id']).get('semantic_pending'))
                self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_explicit_customer_is_equivalent_to_company(self):
        for stream in (False,True):
            self.calls.clear()
            r=self.turn('تعداد تیکت‌های باز مشتری «'+data.NAME+'»',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['table']['rows'],[{'total_count':3}])
            self.assertEqual(len(self.calls),2)

    def test_owner_filter_uses_only_observed_owner_ids_in_the_same_source(self):
        for stream in (False,True):
            self.calls.clear()
            first=self.turn('تعداد تیکت‌های باز نمونه مالکیت',stream)
            r=self.turn('مالک',stream,first['session_id'])
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['table']['rows'],[{'total_count':3}])
            self.assertEqual(len(self.calls),2)
            self.assertEqual(self.calls[0][1],['نمونه مالکیت'])
            self.assertEqual(self.calls[-1][1],[str(UUID(int=301)),0])
            self.assertTrue(all('JOIN' not in c[0] for c in self.calls))
            self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_owner_success_has_the_complete_data_contract_used_by_the_panel(self):
        for question in ('تعداد تیکت‌های باز مالک «نمونه مالکیت»',
                         'تیکت‌های باز مالک «نمونه مالکیت» را نشان بده'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):
                    self.calls.clear()
                    result=self.turn(question,stream)
                    meta=result['meta']
                    self.assertEqual(meta['status'],'done',result)
                    self.assertEqual(meta.get('source_type'),'prepared_sql')
                    self.assertEqual(meta.get('intent'),'DATA')
                    self.assertIs(meta.get('query_executed'),True)
                    self.assertIs(type(meta.get('row_count')),int)
                    self.assertGreaterEqual(meta['row_count'],0)
                    self.assertEqual(len(self.calls),2)
                    self.assertEqual(len(self.service._sessions.get(result['session_id'])),2)
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_owner_missing_duplicate_and_uncovered_filter_do_not_execute_count(self):
        for stream in (False,True):
            self.calls.clear()
            r=self.turn('تعداد تیکت‌های مالک «نام ناموجود»',stream)
            self.assertEqual(r['meta']['reason'],'owner_not_found',r)
            self.assertEqual(len(self.calls),1)
            self.assertNotEqual(r['meta']['status'],'done')
            self.db_fixture.execute('UPDATE dbo.Incident SET OwnerId=? WHERE IncidentId=?',
                (str(UUID(int=302)),str(UUID(int=1001))))
            self.calls.clear()
            r=self.turn('تعداد تیکت‌های مالک «نمونه مالکیت»',stream)
            self.assertEqual(r['meta']['reason'],'owner_ambiguous',r)
            self.assertEqual(len(self.calls),1)
            self.calls.clear()
            r=self.turn('تعداد تیکت‌های مالک «نمونه مالکیت» با اولویت بالا',stream)
            self.assertNotEqual(r['meta']['status'],'done')
            self.assertEqual(self.calls,[])

    def test_choices_are_session_bound_and_do_not_reuse_another_topic(self):
        first=self.turn('تعداد تیکت‌های '+data.NAME)
        other=self.turn('مشتری')
        self.assertNotEqual(other['meta']['status'],'done')
        self.assertEqual(self.calls,[])
        self.turn('سلام',session=first['session_id'])
        self.turn('مشتری',session=first['session_id'])
        self.assertEqual(self.calls,[])

    def test_partial_honorific_offers_existing_names_and_requires_confirmation(self):
        for stream in (False,True):
            self.calls.clear()
            first=self.turn('تعداد تیکت‌های باز خانم مالکیت',stream)
            role=self.turn('مالک',stream,first['session_id'])
            self.assertEqual(role['meta']['status'],'clarify',role)
            self.assertEqual(role['meta'].get('name_options'),['نمونه مالکیت'])
            self.assertEqual(len(self.calls),2)
            self.assertTrue(all('COUNT' not in c[0] for c in self.calls))
            answer=self.turn('نمونه مالکیت',stream,first['session_id'])
            self.assertEqual(answer['meta']['status'],'done',answer)
            self.assertEqual(answer['table']['rows'],[{'total_count':3}])
            self.assertEqual(len(self.calls),4)
            self.assertEqual(len(self.service._sessions.get(first['session_id'])),6)
            self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_partial_owner_does_not_silently_choose_a_matching_user(self):
        self.db_fixture.execute('INSERT INTO dbo.SystemUser VALUES (?,?)',(str(UUID(int=305)),'نام دیگر مالکیت'))
        r=self.turn('تعداد تیکت‌های مالک خانم مالکیت')
        self.assertEqual(r['meta']['status'],'clarify',r)
        self.assertEqual(set(r['meta'].get('name_options',[])),{'نمونه مالکیت','نام دیگر مالکیت'})
        self.assertEqual(len(self.calls),2)
        self.assertTrue(all('COUNT' not in c[0] for c in self.calls))
        self.calls.clear()
        other=self.turn('نام دیگر مالکیت')
        self.assertNotEqual(other['meta']['status'],'done')
        self.assertEqual(self.calls,[])


if __name__=='__main__':unittest.main()
