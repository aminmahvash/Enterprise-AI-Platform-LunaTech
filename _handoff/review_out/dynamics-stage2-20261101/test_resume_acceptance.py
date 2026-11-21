"""Continuation under the existing grant: no real SQL/network/model/config."""
import io,json,os,pathlib,runpy,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from app.sql_agent import owner_runtime,owner_enrollment
from app.core import config as settings_module
from test_stage2_owner_tools import OwnerTools,CUSTOMER,NAME


def module():
    ns=runpy.run_path(str(pathlib.Path(__file__).with_name('owner_stage2_live_acceptance.py')),run_name='resume_test')
    ns['verify_source'].__globals__['SOURCE_STAMP']=pathlib.Path(os.environ['TEMP'])/'test-stamp.json'
    return ns


class Resume(unittest.TestCase):
    def run_chain(self,large=False):
        ns=module();fixture=OwnerTools('test_case28_states_scope_sort_and_second_normal_sse');fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.db.execute('UPDATE dbo.Incident SET CustomerIdName=? WHERE CustomerId=?',(NAME,CUSTOMER))
        if large:
            for number in range(10,22):
                fixture.insert('incident',IncidentId=fixture.id(number),CustomerId=CUSTOMER,CustomerIdName=NAME,
                    CustomerIdType=1,StateCode=0,PriorityCode=3,Title='SYNTHETIC',CreatedOn='2026-02-'+str(number-9).zfill(2))
        # Last note with an attachment must still win the deterministic tie.
        fixture.insert('annotation',AnnotationId=fixture.id(801),ObjectId=fixture.id(1),ObjectTypeCode=112,
            Subject='SYNTHETIC_NOTE',NoteText='SYNTHETIC_UNTRUSTED_NOTE',CreatedOn='2026-03-01',IsDocument=0)
        fixture.insert('annotation',AnnotationId=fixture.id(802),ObjectId=fixture.id(1),ObjectTypeCode=112,
            Subject='SYNTHETIC_ATTACHMENT',NoteText=None,CreatedOn='2026-03-01',IsDocument=1)
        private=ns['PRIVATE_SENDS'];execute=fixture.execute_sql
        def recorded(sql,params=None):
            private.append((sql,tuple(params or [])));return execute(sql,params)
        fixture.executor.execute.side_effect=recorded
        class Boundary:
            _settings=fixture.agent._settings
            def exec_readonly(self,sql,params=None,**kw):
                result=recorded(sql,params);return dict(columns=result.columns,rows=result.rows,truncated=result.truncated)
        acceptance=object.__new__(ns['Acceptance']);acceptance.snapshot=fixture.store.apply(fixture.snapshot)
        acceptance.client=Boundary();acceptance.service=fixture.service;acceptance.report=dict(cases=[],layers={})
        acceptance.save=lambda:None
        def ask(label,question,*,stream=False,sid=None):
            result=fixture.request(question,stream,sid)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            case=dict(label=label,layer='SSE' if stream else 'Normal');acceptance.report['cases'].append(case)
            return result,case
        acceptance.ask=ask
        self.assertTrue(acceptance.resume_customer_smoke())
        self.assertEqual(len(fixture.calls),15)  # A fresh native preflight adds 13 => 28.
        self.assertEqual(len(acceptance.report['cases']),6)
        self.assertTrue(all(case['match'] for case in acceptance.report['cases']))
        self.assertTrue(acceptance.report['cases'][1]['normal_sse_count_parity'])
        self.assertEqual(acceptance.report['cases'][-1]['note_result'],'present')
        for sql,params in fixture.calls:self.assertNotIn('DocumentBody',sql)

    def test_normal_sse_parity_and_normal_chain_in_fifteen_synthetic_reads(self):self.run_chain()
    def test_more_than_ten_open_records_preserve_sort_membership_and_note(self):self.run_chain(large=True)

    def test_resuming_never_reenrolls_or_resets_budget(self):
        ns=module();scope=ns['resume_main'].__globals__
        with tempfile.TemporaryDirectory() as folder:
            out=pathlib.Path(folder);document=dict(scope_hash='SYNTHETIC_SCOPE')
            review=dict(review=document,review_hash=owner_enrollment.digest(document));file=out/'review.json';file.write_text(json.dumps(review))
            config=dict(authorized_from='2026-11-01T21:54:00+00:00',authorized_until='2026-11-02T01:54:00+00:00',
                        scope_hash=document['scope_hash'],review_hash=review['review_hash'])
            budget=Mock();budget.inspect.return_value=dict(phase='automatic',automatic=22,owner=0)
            client=Mock();client.metrics.side_effect=[dict(sql_total=35),dict(sql_total=50),dict(sql_total=50)]
            app=SimpleNamespace(state=SimpleNamespace(owner_sessions=SimpleNamespace(issue_bootstrap=Mock(return_value='SYNTHETIC'))))
            accept=Mock();accept.resume_customer_smoke.return_value=True
            thread=Mock();thread.is_alive.return_value=False
            with patch.dict(scope,OUT=out,start_server=Mock(return_value=(Mock(),thread,Mock())),stop_server=Mock(),
                            Acceptance=Mock(return_value=accept)),patch.object(owner_enrollment,'review_document',return_value=(document,{},None)),\
                 patch.object(owner_enrollment,'registered_budget',return_value=budget),\
                 patch.object(owner_runtime,'load_config',return_value=config),patch.object(owner_runtime,'setup_config',side_effect=AssertionError('NO_ENROLLMENT')) as setup,\
                 patch.object(owner_runtime,'OwnerReadOnlyClient',return_value=client) as factory,\
                 patch.object(owner_runtime,'build_runtime',return_value=app),\
                 patch.object(owner_runtime,'existing_profile',return_value=('synthetic',{})),\
                 patch.object(settings_module,'get_settings',return_value=SimpleNamespace()),\
                 patch.object(scope['webbrowser'],'open',return_value=False),patch('sys.stdout',io.StringIO()):
                ns['resume_main'](file)
            setup.assert_not_called();budget.activate.assert_not_called();budget.claim_owner.assert_not_called()
            self.assertEqual(factory.call_args.kwargs['actor'],'automatic')
            self.assertIs(factory.call_args.kwargs['budget'],budget)
            self.assertEqual(json.loads((out/'live-stage2-resume-results.json').read_text())['status'],'resumed_smoke_complete')

    def test_failed_local_gates_have_no_sql_model_plan_or_runtime_effects(self):
        ns=module();scope=ns['resume_main'].__globals__
        for kind in ('scope','expired','quota','owner_phase'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as folder:
                out=pathlib.Path(folder);document=dict(scope_hash='SYNTHETIC_SCOPE')
                review=dict(review=document,review_hash=owner_enrollment.digest(document));file=out/'review.json';file.write_text(json.dumps(review))
                config=dict(scope_hash=document['scope_hash'],review_hash='WRONG' if kind=='scope' else review['review_hash'])
                budget=Mock();budget.inspect.return_value=dict(phase='owner' if kind=='owner_phase' else 'automatic',
                    automatic=23 if kind=='quota' else 22,owner=0)
                if kind=='expired':budget.inspect.side_effect=PermissionError('AUTHORIZATION_EXPIRED')
                before={p.name:p.read_bytes() for p in out.iterdir()}
                with patch.dict(scope,OUT=out),patch.object(owner_enrollment,'review_document',return_value=(document,{},None)),\
                     patch.object(owner_enrollment,'registered_budget',return_value=budget),\
                     patch.object(owner_runtime,'load_config',return_value=config),\
                     patch.object(owner_runtime,'OwnerReadOnlyClient',side_effect=AssertionError('NO_SQL')) as factory,\
                     patch.object(owner_runtime,'build_runtime',side_effect=AssertionError('NO_RUNTIME')) as build:
                    with self.assertRaises((PermissionError,RuntimeError)):ns['resume_main'](file)
                factory.assert_not_called();build.assert_not_called()
                self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()})


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(Resume(name) for name in Resume.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
