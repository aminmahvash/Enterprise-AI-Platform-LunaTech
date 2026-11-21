"""Owner definition: a recorded qualifying-opportunity link, not a state code."""
import unittest
from dataclasses import replace
from uuid import UUID
import test_sql_agent_role_continuation as fixture


class LinkedLeads(unittest.TestCase):
    execute=fixture.RoleContinuation.execute
    turn=fixture.RoleContinuation.turn
    def setUp(self):
        fixture.RoleContinuation.setUp(self)
        self.principal.sql_grant=replace(self.principal.sql_grant,approved_contracts=('lead_qualifying_opportunity_link',))
        self.db_fixture.execute('CREATE TABLE dbo.LeadBase (LeadId TEXT,Subject TEXT,QualifyingOpportunityId TEXT,StateCode INTEGER)')
        for i,(link,state) in enumerate(((str(UUID(int=700)),0),(None,1),(str(UUID(int=701)),1),(None,0))):
            self.db_fixture.execute('INSERT INTO dbo.LeadBase VALUES (?,?,?,?)',(str(UUID(int=500+i)),'سرنخ نمونه',link,state))

    def test_link_count_normal_sse_uses_the_recorded_link_not_qualification_status(self):
        for q in ('چندتا از سرنخ ها به فرصت تبدیل شده اند',
                  'چند سرنخ به فرصت تبدیل شده؟','تعداد سرنخ‌های تبدیل‌شده به فرصت'):
            for stream in (False,True):
                with self.subTest(question=q,stream=stream):
                    self.calls.clear();r=self.turn(q,stream)
                    self.assertEqual(r['meta']['status'],'done',r)
                    self.assertEqual(r['table']['rows'],[{'total_count':2}])
                    self.assertEqual(len(self.calls),1)
                    # sqlglot emits NOT column IS NULL: assert the effective
                    # predicate AST, not an equivalent spelling of SQL.
                    import sqlglot
                    from sqlglot import exp
                    predicate=sqlglot.parse_one(self.calls[0][0],read='tsql').args['where'].this
                    self.assertIsInstance(predicate,exp.Not)
                    self.assertIsInstance(predicate.this,exp.Is)
                    self.assertEqual(predicate.this.this.name,'QualifyingOpportunityId')
                    self.assertIsInstance(predicate.this.expression,exp.Null)
                    self.assertNotIn('StateCode',self.calls[0][0]);self.assertNotIn('JOIN',self.calls[0][0])
                    self.assertEqual(len(self.service._sessions.get(r['session_id'])),2)
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_unapproved_definition_extra_filter_and_driver_failure_are_not_success(self):
        for q in ('تعداد سرنخ‌های تبدیل‌شده به فرصت دیروز','تعداد سرنخ‌های تبدیل‌شده به فرصت با نام نمونه'):
            self.calls.clear();r=self.turn(q)
            self.assertNotEqual(r['meta']['status'],'done',r);self.assertEqual(self.calls,[])
        self.principal.sql_grant=replace(self.principal.sql_grant,approved_contracts=())
        self.calls.clear();r=self.turn('چند سرنخ به فرصت تبدیل شده؟')
        self.assertNotEqual(r['meta']['status'],'done',r);self.assertEqual(self.calls,[])
        self.principal.sql_grant=replace(self.principal.sql_grant,approved_contracts=('lead_qualifying_opportunity_link',))
        self.failure=RuntimeError('SYNTHETIC_DRIVER_FAILURE')
        for stream in (False,True):
            r=self.turn('چند سرنخ به فرصت تبدیل شده؟',stream)
            self.assertEqual(r['meta']['status'],'execution_failed',r)
            self.assertNotIn('SYNTHETIC_DRIVER_FAILURE',str(r))


if __name__=='__main__':unittest.main()
