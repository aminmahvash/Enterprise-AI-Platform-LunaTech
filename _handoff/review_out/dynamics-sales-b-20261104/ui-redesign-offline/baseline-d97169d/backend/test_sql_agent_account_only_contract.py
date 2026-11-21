"""Owner-approved account-only customer contract; guarded synthetic boundaries."""
import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
import test_sql_agent_finding_a as offline
import test_incident_customer_count_contract as fixture
from app.sql_agent import catalog


class AccountOnlyContract(unittest.TestCase):
    ask = fixture.CustomerCountContract.ask
    execute = fixture.CustomerCountContract.execute

    def setUp(self):
        fixture.CustomerCountContract.setUp(self)
        self.current_snapshot = replace(self.snapshot, relationships=tuple(
            r for r in self.snapshot.relationships if r['name']=='incident_customer_account'))

    def test_one_account_lookup_then_typed_count_without_contact_lookup(self):
        for question in ('تعداد تیکت‌های مشتری '+fixture.NAME, 'شرکت '+fixture.NAME+' چند تیکت دارد؟'):
            for stream in (False, True):
                with self.subTest(question=question, stream=stream):
                    self.calls.clear()
                    result, answer, terminal = self.ask(stream, question)
                    self.assertEqual(result['meta']['status'], 'done', result)
                    self.assertEqual(result['table']['rows'], [{'total_count':7}])
                    self.assertEqual(len(self.calls), 2)
                    self.assertEqual(result['meta']['data_reads'],2)
                    self.assertNotIn('Contact', self.calls[0][0])
                    self.assertEqual(self.calls[-1][1], [fixture.ACCOUNT,1])
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()
                    self.assertEqual(self.service._sessions.get(result['session_id'])[-1]['content'], answer)
                    self.assertEqual(self.service._sessions.get(result['session_id'])[-1].get('meta',{}).get('status'),'done')
                    if terminal:self.assertEqual(terminal['status'],'done')

    def test_duplicate_missing_and_contact_only_name_never_read_tickets(self):
        self.db_fixture.execute('INSERT INTO dbo.Account VALUES (?,?)', ('00000000-0000-0000-0000-000000000999',fixture.NAME))
        for name, reason in ((fixture.NAME,'customer_ambiguous'),('شرکت نمونه ناموجود','customer_not_found'),
                             ('نمونه ب','customer_not_found')):
            for stream in (False,True):
                with self.subTest(name=name,stream=stream):
                    self.calls.clear()
                    result, answer, terminal=self.ask(stream,'تعداد تیکت‌های مشتری '+name)
                    self.assertEqual(result['meta']['status'],'clarify',result)
                    self.assertEqual(result['meta']['reason'],reason)
                    self.assertEqual(len(self.calls),1)
                    self.assertEqual(result['meta']['data_reads'],1)
                    self.assertNotIn('Contact',self.calls[0][0]);self.assertNotIn('Incident',self.calls[0][0])
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()
                    if terminal:self.assertEqual(terminal['status'],'clarify')

    def test_special_literal_and_temporal_word_in_company_name(self):
        for name in ("نمونه O'Brien%",'دیروز','نمونه كيان'):
            self.db_fixture.execute('UPDATE dbo.Account SET Name=? WHERE AccountId=?',(name,fixture.ACCOUNT))
            for stream in (False,True):
                with self.subTest(name=name,stream=stream):
                    self.calls.clear()
                    result, answer, terminal=self.ask(stream,'شرکت '+name+' چند تیکت دارد؟')
                    self.assertEqual(result['meta']['status'],'done',result)
                    self.assertEqual(self.calls[0][1],[name])
                    self.assertEqual(len(self.calls),2)
                    self.assertEqual(result['table']['rows'],[{'total_count':7}])
                    self.provider.assert_not_called()

    def test_unapproved_name_or_status_filter_is_not_dropped(self):
        self.current_snapshot=replace(self.current_snapshot,relationships=())
        for question in ('شرکت نمونه الف چند تیکت دارد؟','شرکت نمونه الف چند تیکت باز دارد؟'):
            self.calls.clear()
            result, answer, terminal=self.ask(False,question)
            self.assertNotEqual(result['meta']['status'],'done')
            self.assertEqual(self.calls,[])
            self.provider.assert_not_called()

    def test_server_contract_opt_in_is_request_local_and_default_closed(self):
        original=replace(self.current_snapshot,relationships=())
        approved=replace(self.principal.sql_grant,approved_contracts=('incident_customer_account',))
        ordinary=self.principal.sql_grant
        with ThreadPoolExecutor(max_workers=2) as pool:
            snapshots=list(pool.map(lambda grant:catalog.with_approved_contracts(replace(original,access_grant=grant)),(approved,ordinary)))
        self.assertEqual([len(s.relationships) for s in snapshots],[1,0])
        self.assertEqual(snapshots[0].relationships[0]['to'],'account')
        self.assertEqual(original.relationships,())
        with self.assertRaises(catalog.SqlAccessDenied):
            catalog.with_approved_contracts(replace(original,access_grant=replace(approved,approved_contracts=('unapproved_relation',))))


if __name__=='__main__':unittest.main()
