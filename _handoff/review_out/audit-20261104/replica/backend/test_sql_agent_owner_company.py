"""D4: existing exact account resolver and bound incident reads, offline only."""
import unittest
from dataclasses import replace
from uuid import UUID
import test_sql_agent_finding_a as offline
import test_sql_agent_account_only_contract as account_fixture
import test_incident_customer_count_contract as fixture


class OwnerCompany(unittest.TestCase):
    ask = fixture.CustomerCountContract.ask
    execute = fixture.CustomerCountContract.execute

    def setUp(self):
        account_fixture.AccountOnlyContract.setUp(self)
        present = {x[1] for x in self.db_fixture.execute('PRAGMA dbo.table_info(Incident)')}
        for column in self.current_snapshot.sources['incident']['columns']:
            if column not in present:
                self.db_fixture.execute('ALTER TABLE dbo.Incident ADD COLUMN ['+column+'] '+
                                        ('INTEGER' if column in ('StateCode','StatusCode') else 'TEXT'))
        self.db_fixture.execute("UPDATE dbo.Incident SET StateCode=1, StatusCode=5, CreatedOn='2026-10-27T10:00:00'")
        for i in range(3):
            self.db_fixture.execute('UPDATE dbo.Incident SET StateCode=0,StatusCode=? WHERE IncidentId=?',
                                    (i+1,str(UUID(int=1000+i))))

    def check(self, question, stream, expected=3):
        self.calls.clear()
        result,answer,terminal = self.ask(stream, question)
        self.assertEqual(result['meta']['status'],'done',result)
        self.assertEqual(result['table']['rows'],[{'total_count':expected}])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[-1][1],[fixture.ACCOUNT,1,0])
        self.assertIn('[StateCode] = ?',self.calls[-1][0])
        self.provider.assert_not_called();self.agent.answer.assert_not_called()
        history=self.service._sessions.get(result['session_id'])
        self.assertEqual([m['role'] for m in history],['user','assistant'])
        self.assertEqual(history[1]['content'],answer)
        self.assertEqual(history[1]['meta']['status'],'done')
        if terminal:self.assertEqual(terminal['status'],'done')

    def test_company_before_and_after_entity_preserves_typed_open_count(self):
        for question in ('شرکت '+fixture.NAME+' چند تیکت باز داره؟',
                         'تعداد تیکت‌های باز شرکت '+fixture.NAME,
                         'چند تیکت باز برای شرکت '+fixture.NAME+' داریم؟',
                         'شرکت «'+fixture.NAME+'» چنتا تیکت فعال دارد؟'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):self.check(question,stream)

    def test_unicode_quotes_and_wildcards_remain_exact_bound_values(self):
        for name in ('نمونه كيان','نمونه کیان','نمونه ياس','نمونه یاس','نمونه\u200cالف',
                     "نمونه O'Brien%_[x]", "نمونه '; DROP TABLE X;--"):
            self.db_fixture.execute('UPDATE dbo.Account SET Name=? WHERE AccountId=?',(name,fixture.ACCOUNT))
            for stream in (False,True):
                with self.subTest(name=name,stream=stream):
                    self.check('تعداد تیکت‌های باز شرکت «'+name+'»',stream)
                    self.assertEqual(self.calls[0][1],[name])
                    self.assertNotIn(name,self.calls[0][0])
                    self.assertNotIn('LIKE',self.calls[0][0])

    def test_account_missing_duplicate_contact_only_and_no_related_records_are_distinct(self):
        for stream in (False,True):
            for name,reason in (('نمونه ناموجود','customer_not_found'),('نمونه ب','customer_not_found')):
                self.calls.clear();r,a,t=self.ask(stream,'تعداد تیکت‌های باز شرکت «'+name+'»')
                self.assertEqual(r['meta']['status'],'clarify',r)
                self.assertEqual(r['meta']['reason'],reason)
                self.assertEqual(len(self.calls),1)
                self.assertIn('شرکتی با این نام پیدا نشد',a)
                history=self.service._sessions.get(r['session_id'])
                self.assertEqual([m['role'] for m in history],['user','assistant'])
                self.assertEqual(history[-1]['content'],a)
                self.assertEqual(history[-1]['meta']['status'],'clarify')
            self.calls.clear();r,a,t=self.ask(stream,'تعداد تیکت‌های باز شرکت «نمونه صفر»')
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['table']['rows'],[{'total_count':0}])
            self.assertEqual(len(self.calls),2)
            self.assertEqual(r['meta']['data_reads'],2)
        self.db_fixture.execute('INSERT INTO dbo.Account VALUES (?,?)',(str(UUID(int=900)),fixture.NAME))
        for stream in (False,True):
            self.calls.clear();r,a,t=self.ask(stream,'تعداد تیکت‌های باز شرکت «'+fixture.NAME+'»')
            self.assertEqual(r['meta']['status'],'clarify',r)
            self.assertEqual(r['meta']['reason'],'customer_ambiguous')
            self.assertEqual(len(self.calls),1)
            self.assertEqual(len(r['table']['rows']),2)
            history=self.service._sessions.get(r['session_id'])
            self.assertEqual([m['role'] for m in history],['user','assistant'])
            self.assertEqual(history[-1]['content'],a)
            self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_open_company_list_is_bounded_and_does_not_become_count(self):
        for stream in (False,True):
            self.calls.clear();r,a,t=self.ask(stream,'تیکت‌های باز شرکت «'+fixture.NAME+'» را نشان بده')
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['meta']['answer_type'],'list')
            self.assertEqual(len(r['table']['rows']),3)
            self.assertEqual(len(self.calls),2)
            self.assertEqual(self.calls[-1][1],[fixture.ACCOUNT,1,0])
            self.assertNotIn('COUNT',self.calls[-1][0])
            self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_extra_conditions_or_unverified_relationship_never_become_partial_reads(self):
        for question in ('تعداد تیکت‌های باز شرکت «'+fixture.NAME+'» با اولویت بالا',
                         'شرکت «'+fixture.NAME+'» چند فرصت باز دارد؟'):
            for stream in (False,True):
                self.calls.clear();r,a,t=self.ask(stream,question)
                self.assertNotEqual(r['meta']['status'],'done',r)
                self.assertEqual(self.calls,[])
                self.provider.assert_not_called();self.agent.answer.assert_not_called()
        self.current_snapshot=replace(self.current_snapshot,relationships=())
        self.calls.clear();r,a,t=self.ask(False,'تعداد تیکت‌های باز شرکت «'+fixture.NAME+'»')
        self.assertNotEqual(r['meta']['status'],'done')
        self.assertEqual(self.calls,[])

    def test_distinct_spellings_are_not_folded_and_unconfirmed_state_map_stops_lookup(self):
        second=str(UUID(int=991))
        self.db_fixture.execute('UPDATE dbo.Account SET Name=? WHERE AccountId=?',('نمونه كيان',fixture.ACCOUNT))
        self.db_fixture.execute('INSERT INTO dbo.Account VALUES (?,?)',(second,'نمونه کیان'))
        for name,expected in (('نمونه كيان',3),('نمونه کیان',0)):
            self.calls.clear();r,a,t=self.ask(False,'تعداد تیکت‌های باز شرکت «'+name+'»')
            self.assertEqual(r['table']['rows'],[{'total_count':expected}])
            self.assertEqual(self.calls[0][1],[name])
        sources={k:dict(v) for k,v in self.current_snapshot.sources.items()}
        sources['incident']['option_values']=dict(sources['incident']['option_values'])
        sources['incident']['option_values']['StateCode']={'status':'unverified','values':[]}
        self.current_snapshot=replace(self.current_snapshot,sources=sources)
        for stream in (False,True):
            self.calls.clear();r,a,t=self.ask(stream,'تعداد تیکت‌های باز شرکت «نمونه كيان»')
            self.assertNotEqual(r['meta']['status'],'done')
            self.assertEqual(self.calls,[])


if __name__=='__main__':unittest.main()
