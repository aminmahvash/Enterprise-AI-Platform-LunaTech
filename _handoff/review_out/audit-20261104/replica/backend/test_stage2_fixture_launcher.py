"""Offline I/O contracts: strict SQL fixture, loopback readiness and CSRF."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import test_golden_offline as golden
import run_owner_pilot as launcher

class StrictFixture(unittest.TestCase):
    def test_zero_count_and_invalid_sql_and_binds(self):
        with patch.object(golden,'INCIDENTS',[]):
            rows,_=golden._fake_sql_execute(None,'SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident',[],'Incident',1)
            self.assertEqual(rows,[{'total_count':0}])
            rows,_=golden._fake_sql_execute(None,'SELECT COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident WHERE CustomerId=?',[golden.GUID_ACCT_NIROO],'Incident',1)
            self.assertEqual(rows,[{'total_count':0}])
        for sql,params in [('SELECT COUNT_BIG(MissingColumn) FROM dbo.Incident',[]),
                           ('SELECT Title FROM dbo.Incident WHERE CustomerId=?',[]),
                           ('SELECT Title FROM dbo.Incident',[1]),
                           ('DELETE FROM dbo.Incident',[]),('SELECT Title FROM dbo.Unknown',[]),
                           ('SELECT Title FROM dbo.Incident; SELECT Title FROM dbo.Incident',[])]:
            with self.subTest(sql=sql),self.assertRaises(ValueError):
                golden._fake_sql_execute(None,sql,params,'Incident',10)

    def test_counts_are_derived_from_real_fixture_rows_and_filters(self):
        for entity,data,column in [('OpportunityBase',golden.OPPORTUNITIES,'OpportunityId'),('LeadBase',golden.LEADS,'LeadId')]:
            for values in ([],[1]):
                sql='SELECT COUNT_BIG('+column+') AS total_count FROM dbo.'+entity+(' WHERE StatusCode=?' if values else '')
                rows,_=golden._fake_sql_execute(None,sql,values,entity,1)
                self.assertEqual(rows,[{'total_count':sum(not values or row['status_code']==values[0] for row in data)}])

    def test_incident_coverage_rejects_a_wrong_state_binding(self):
        from app.services.filter_coverage import extract_question_conditions,conditions_from_query_plan,missing_conditions
        wanted=extract_question_conditions('فقط بازها',route='INCIDENT_CUSTOMER_SQL')
        wrong=conditions_from_query_plan(route='INCIDENT_CUSTOMER_SQL',statuses=[99],status_canonicals=['open'])
        self.assertEqual(missing_conditions(wanted,wrong),{'status':{'incident:open'}})

    def test_root_is_only_a_canonical_wrapper(self):
        text=(Path(__file__).resolve().parents[1]/'test_golden_offline.py').read_text(encoding='utf-8')
        self.assertIn('runpy.run_path',text);self.assertNotIn('def _fake_sql_execute',text)

class Readiness(unittest.TestCase):
    def test_success_and_failed_readiness_are_bounded(self):
        server=SimpleNamespace(should_exit=False)
        local=Mock();factory=Mock();factory.return_value.__enter__=Mock(return_value=local)
        factory.return_value.__exit__=Mock(return_value=False)
        local.get.side_effect=[RuntimeError('SYNTHETIC_STARTING'),SimpleNamespace(status_code=200,json=lambda:{'ready':True})]
        self.assertTrue(launcher.wait_until_ready(server,18001,pause=lambda _:None,client_factory=factory))
        self.assertEqual(local.get.call_count,2)
        self.assertEqual(local.get.call_args.args,('http://127.0.0.1:18001/api/local-owner/ready',))
        local.get.side_effect=None;local.get.return_value=SimpleNamespace(status_code=503,json=lambda:{'ready':False})
        local.get.reset_mock()
        self.assertFalse(launcher.wait_until_ready(server,18001,attempts=3,pause=lambda _:None,client_factory=factory))
        self.assertEqual(local.get.call_count,3)
        local.get.reset_mock();server.should_exit=True
        self.assertFalse(launcher.wait_until_ready(server,18001,client_factory=factory))
        local.get.assert_not_called()

    def test_launcher_has_no_legacy_fallback(self):
        text=(Path(__file__).resolve().parents[1]/'launcher.bat').read_text(encoding='utf-8')
        self.assertNotIn('start_local.bat',text)
        self.assertIn('run_owner_pilot.py',text);self.assertIn('-B',text)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (StrictFixture,Readiness) for name in cls.__dict__ if name.startswith('test_'))

if __name__=='__main__':unittest.main()
