"""Real owner-grant dispatch must enforce the narrowed pilot scope locally."""
import unittest
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import test_sql_agent_finding_a as support
from app.core.auth import get_authorized_principal
from app.sql_agent import catalog


class OwnerScope(support.OfflineFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        snapshot=catalog.get_active_sources()
        grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
            datetime.now(timezone.utc)+timedelta(hours=1))
        self.app.dependency_overrides[get_authorized_principal]=lambda:SimpleNamespace(
            user_id='fixture',organization_id='fixture',sql_grant=grant,auth_source='explicit_owner_single_operator',
            week_start=5,pair_key=lambda:'fixture:fixture')

    def stopped(self,q,reason,sql):
        answers=[]
        for stream in (False,True):
            self.reset_spies([sql]);r,a,e=self.visible(q,stream)
            self.assertEqual(r['meta']['status'],'unsupported',r)
            self.assertEqual(r['meta']['reason'],reason)
            self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
            self.assertEqual(r['meta']['llm_calls'],0);self.assertEqual(r['meta']['data_reads'],0)
            h=self.service._sessions.get(r['session_id'])
            self.assertEqual([m['role'] for m in h],['user','assistant'])
            self.assertEqual(h[-1]['content'],a)
            self.assertEqual(h[-1]['meta']['status'],'unsupported')
            if e:self.assertEqual(e[-1]['status'],'unsupported')
            answers.append(a)
        self.assertEqual(answers[0],answers[1])

    def test_optional_whole_count_stops_without_cost_approval(self):
        self.stopped('تعداد کل اشخاص را بشمار','full_count_cost_unverified','SELECT COUNT(*) AS n FROM dbo.Contact')

    def test_model_path_cannot_export_the_original_question(self):
        self.stopped('اشخاص فعال را نشان بده','provider_payload_unverified',
            'SELECT TOP 2 ContactId,FullName,StateCode FROM dbo.Contact WHERE StateCode=0 ORDER BY ContactId')

    def test_independent_name_filter_is_outside_scope_without_export(self):
        self.stopped('مشتریان که نامشان با نمونه شروع می شود را فهرست کن','owner_scope_unsupported',
            "SELECT TOP 2 AccountId,Name FROM dbo.Account WHERE Name LIKE N'نمونه%' ORDER BY AccountId")

    def test_existing_prepared_list_is_preserved_and_date_still_stops(self):
        self.reset_spies();self.executor.execute.side_effect=self.execute_fixture
        r,a,e=self.visible('فرصت‌های باز',False)
        self.assertEqual(r['meta']['status'],'done',r)
        self.assertEqual(self.executor.execute.call_count,1)
        self.provider.generate.assert_not_called()
        self.reset_spies();r,a,e=self.visible('تیکتهای امروز',True)
        self.assertEqual(r['meta']['status'],'clarify',r)
        self.assertEqual(r['meta']['reason'],'date_configuration_unverified')
        self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()

    def test_existing_status_filtered_count_is_not_a_whole_source_count(self):
        for stream in (False,True):
            self.reset_spies();self.executor.execute.side_effect=self.execute_fixture
            r,a,e=self.visible('چند فرصت باز داریم؟',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['meta']['answer_type'],'count')
            self.assertEqual(r['table']['rows'],[{'total_count':7}])
            self.assertEqual(self.executor.execute.call_count,1)
            self.assertEqual(self.executor.execute.call_args.args[1],[1,2])
            self.provider.generate.assert_not_called()
        self.reset_spies();r,a,e=self.visible('تعداد تیکتهای امروز',False)
        self.assertEqual(r['meta']['status'],'clarify',r)
        self.assertEqual(r['meta']['reason'],'date_configuration_unverified')
        self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()


class OwnerScopeCompany(unittest.TestCase):
    def test_owner_restrictions_keep_the_required_company_filter_enabled(self):
        import test_sql_agent_owner_company as company
        company.OwnerCompany.setUp(self)
        self.principal.auth_source='explicit_owner_single_operator'
        result,answer,terminal=self.ask(False,'تعداد تیکت‌های باز شرکت «نمونه الف»')
        self.assertEqual(result['meta']['status'],'done',result)
        self.assertEqual(result['table']['rows'],[{'total_count':3}])
        self.assertEqual(len(self.calls),2)
        self.provider.assert_not_called();self.agent.answer.assert_not_called()

    from test_sql_agent_owner_company import OwnerCompany as _fixture
    ask=_fixture.ask
    execute=_fixture.execute


if __name__=='__main__':unittest.main()
