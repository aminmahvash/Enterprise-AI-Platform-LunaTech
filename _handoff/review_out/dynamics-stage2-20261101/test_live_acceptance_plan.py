"""Review live-plan SQL/state with real owner fixture, no network/config reads."""
import json,os,pathlib,runpy,unittest
from types import SimpleNamespace
from test_stage2_owner_tools import OwnerTools,CUSTOMER


class Plan(unittest.TestCase):
    def run_plan(self,large=False):
        module=runpy.run_path(str(pathlib.Path(__file__).with_name('owner_stage2_live_acceptance.py')),run_name='reviewed_plan')
        module['verify_source'].__globals__['SOURCE_STAMP']=pathlib.Path(os.environ['TEMP'])/'test-stamp.json'
        fixture=OwnerTools('test_case28_states_scope_sort_and_second_normal_sse');fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        if large:
            for number in range(10,22):
                fixture.insert('incident',IncidentId=fixture.id(number),CustomerId=CUSTOMER,CustomerIdType=1,
                    StateCode=0,PriorityCode=3,Title='SYNTHETIC_LOW_PRIORITY',TicketNumber='SYNTHETIC-'+str(number),
                    CreatedOn='2026-02-'+str(number-9).zfill(2)+'T00:00:00')
        private=module['PRIVATE_SENDS'];execute=fixture.execute_sql
        def recorded(sql,params=None):
            private.append((sql,tuple(params or [])))
            return execute(sql,params)
        fixture.executor.execute.side_effect=recorded
        class NativeBoundary:
            _settings=fixture.agent._settings
            def metrics(self):return dict(synthetic_boundary_calls=len(fixture.calls))
            def exec_readonly(self,sql,params=None,**kwargs):
                result=recorded(sql,params)
                return dict(columns=result.columns,rows=result.rows,truncated=result.truncated)
        snapshot=fixture.store.apply(fixture.snapshot)
        number=1000
        for entity,column in (('incident','StateCode'),('incident','PriorityCode'),('opportunity','StatusCode'),
                              ('lead','StateCode')):
            for item in snapshot.sources[entity]['option_values'][column]['values']:
                number+=1
                fixture.insert('stringmap',StringMapId=fixture.id(number),ObjectTypeCode=snapshot.entity_codes[entity],
                    AttributeName=column.lower(),AttributeValue=item['value'],Value=item['label'],LangId=1065)
        acceptance=object.__new__(module['Acceptance'])
        acceptance.snapshot=snapshot;acceptance.client=NativeBoundary();acceptance.service=fixture.service
        acceptance.report=dict(cases=[],layers={});acceptance.save=lambda:None
        def ask(label,question,*,stream=False,sid=None):
            result=fixture.request(question,stream,sid)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            record=dict(label=label,layer='SSE' if stream else 'Normal')
            acceptance.report['cases'].append(record)
            return result,record
        acceptance.ask=ask
        acceptance.metadata()
        self.assertTrue(acceptance.customer_chain())
        if large:
            recent={r[0] for r in fixture.db.execute('SELECT IncidentId FROM dbo.Incident WHERE CustomerId=? AND StateCode=0 ORDER BY CreatedOn DESC,IncidentId DESC LIMIT 10',(CUSTOMER,))}
            ordered={r[0] for r in fixture.db.execute('SELECT IncidentId FROM dbo.Incident WHERE CustomerId=? AND StateCode=0 ORDER BY CASE PriorityCode WHEN 1 THEN 0 WHEN 2 THEN 1 ELSE 2 END,CreatedOn DESC,IncidentId DESC LIMIT 10',(CUSTOMER,))}
            self.assertNotEqual(recent,ordered)
        acceptance.sales()
        self.assertEqual(len(acceptance.report['cases']),13)
        self.assertTrue(all(case['match'] for case in acceptance.report['cases']))
        self.assertEqual(len(fixture.calls),31)  # + 13 permission sends => estimate 44, not a ceiling.
        shape=module['sql_shape']("SELECT [Title] FROM dbo.Incident WHERE [Title]=N'PRIVATE_LITERAL_SENTINEL'")
        self.assertNotIn('PRIVATE_LITERAL_SENTINEL',shape);self.assertIn('MASKED',shape)

    def test_reference_sql_and_complete_chain_use_synthetic_boundary(self):self.run_plan()

    def test_more_than_ten_open_rows_may_change_membership_after_sort(self):self.run_plan(large=True)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(Plan(name) for name in Plan.__dict__ if name.startswith('test_'))

if __name__=='__main__':unittest.main()
