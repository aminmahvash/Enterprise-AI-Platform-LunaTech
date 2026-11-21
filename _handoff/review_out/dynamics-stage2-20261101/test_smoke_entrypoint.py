"""Current main orchestration; real configuration/SQL/provider/network blocked."""
import builtins,io,json,os,pathlib,runpy,sys,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from app.sql_agent import owner_runtime,owner_enrollment
from app.services.model_registry import ModelRegistry
from app.providers.openai import OpenAIProvider
from app.providers.base import ModelServiceError


class Main(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.out=pathlib.Path(self.folder.name)
        self.ns=runpy.run_path(str(pathlib.Path(__file__).with_name('owner_stage2_live_acceptance.py')),run_name='entrypoint_test')
        self.scope=self.ns['main'].__globals__
        document=dict(account='lunatech_local_reader',database='LunaGroup_MSCRM',scope_hash='SYNTHETIC_SCOPE')
        self.review=self.out/'synthetic-review.json'
        self.hash=owner_enrollment.digest(document)
        self.review.write_text(json.dumps(dict(review=document,review_hash=self.hash)))
        self.events=[];self.client=Mock();self.client.actor='runtime';self.client._cached_connection=SimpleNamespace(actor='runtime')
        self.client.metrics.return_value=dict(sql_total=13,sql_automatic=13,sql_owner=0)
        self.client.budget.inspect.return_value=dict(phase='automatic',automatic=13,owner=0)
        self.app=SimpleNamespace(state=SimpleNamespace(owner_sessions=SimpleNamespace(issue_bootstrap=Mock(return_value='SYNTHETIC_BOOTSTRAP'))))
        self.acceptance=Mock();self.acceptance.customer_chain.return_value=True
        self.thread=Mock();self.thread.is_alive.return_value=False
        config=dict(authorized_from='SYNTHETIC_START',authorized_until='SYNTHETIC_END',scope_hash='SYNTHETIC_SCOPE')
        self.setup=Mock(side_effect=lambda **kw:(self.events.append('setup') or (config,self.client)))
        self.build=Mock(side_effect=lambda **kw:(self.events.append('build') or self.app))
        self.start=Mock(side_effect=lambda app:(self.events.append('start') or (Mock(),self.thread,Mock())))
        self.stop=Mock(side_effect=lambda *a:self.events.append('stop'))
        self.browser=Mock(return_value=True)
        self.original_post=Mock(return_value={'id':'SYNTHETIC_RESPONSE_ID','choices':[]})
        patches=[patch.dict(self.scope,OUT=self.out,SOURCE_STAMP=pathlib.Path(os.environ['TEMP'])/'test-stamp.json',
                           Acceptance=Mock(return_value=self.acceptance),start_server=self.start,stop_server=self.stop),
            patch.object(sys,'stdout',io.StringIO()),
            patch.object(sys,'argv',['acceptance','--review',str(self.review)]),patch.object(sys.stdin,'isatty',return_value=True),
            patch.object(owner_runtime,'setup_config',self.setup),patch.object(owner_runtime,'build_runtime',self.build),
            patch.object(owner_runtime,'existing_profile',return_value=('synthetic-owner',dict(provider='custom',model='openai/gpt-oss-120b',id='SYNTHETIC_PROFILE'))),
            patch('app.core.config.get_settings',return_value=SimpleNamespace()),
            patch('pyodbc.connect',side_effect=AssertionError('NO_REAL_SQL_IN_TEST')),
            patch.object(OpenAIProvider,'_post_chat',self.original_post),
            patch.object(ModelRegistry,'installed_models',side_effect=AssertionError('NO_OLLAMA_IN_TEST')),
            patch.object(self.scope['webbrowser'],'open',self.browser),
            patch.object(owner_enrollment,'protect_folder',side_effect=AssertionError('NO_ACL_CHANGE_IN_TEST')),
            patch.object(owner_enrollment.BudgetStore,'write',side_effect=AssertionError('NO_OWNER_OR_BUDGET_WRITE_IN_TEST'))]
        for item in patches:item.start();self.addCleanup(item.stop)

    def run_main(self,response):
        def answer():self.events.append('confirmation');return response
        with patch.object(builtins,'input',side_effect=answer):self.ns['main']()

    def test_invalid_blank_and_decline_have_no_side_effects(self):
        import pyodbc
        for response in ('','no','لغو','SYNTHETIC_WRONG'):
            before={p.name:p.read_bytes() for p in self.out.iterdir()}
            with self.assertRaises(PermissionError):self.run_main(response)
            self.assertEqual(before,{p.name:p.read_bytes() for p in self.out.iterdir()})
        for mocked in (self.setup,self.build,self.start,self.stop,self.browser,self.original_post,pyodbc.connect):mocked.assert_not_called()
        ModelRegistry.installed_models.assert_not_called();owner_enrollment.protect_folder.assert_not_called()
        owner_enrollment.BudgetStore.write.assert_not_called()

    def test_eof_and_interrupt_have_no_side_effects(self):
        for error in (EOFError,KeyboardInterrupt):
            with patch.object(builtins,'input',side_effect=error),self.assertRaises(error):self.ns['main']()
        self.assertEqual([p.name for p in self.out.iterdir()],['synthetic-review.json'])
        self.setup.assert_not_called();self.start.assert_not_called();self.browser.assert_not_called()

    def test_changed_review_is_rejected_before_prompt_or_writes(self):
        self.review.write_text(json.dumps(dict(review={},review_hash='SYNTHETIC_INVALID')))
        with patch.object(builtins,'input') as prompt,self.assertRaises(RuntimeError):self.ns['main']()
        prompt.assert_not_called();self.setup.assert_not_called()
        self.assertEqual([p.name for p in self.out.iterdir()],['synthetic-review.json'])

    def test_valid_main_preserves_one_client_budget_and_restores_hooks(self):
        import pyodbc
        original_connect=pyodbc.connect
        self.run_main(owner_enrollment.confirmation_for(self.hash))
        self.assertEqual(self.events,['confirmation','setup','build','start','stop','build','start','stop'])
        self.setup.assert_called_once();self.assertTrue(self.setup.call_args.kwargs['keep_client'])
        for call in self.build.call_args_list:
            self.assertIs(call.kwargs['preflight_client'],self.client);self.assertFalse(call.kwargs['owns_client'])
        self.acceptance.metadata.assert_called_once();self.acceptance.customer_chain.assert_called_once();self.acceptance.sales.assert_called_once()
        self.assertEqual(self.client.actor,'runtime');self.assertEqual(self.client._cached_connection.actor,'runtime')
        self.client.close.assert_called_once();self.assertIs(pyodbc.connect,original_connect)
        self.assertIs(OpenAIProvider._post_chat,self.original_post)
        report=json.loads((self.out/'live-stage2-results.json').read_text())
        self.assertTrue(report['registered']);self.assertTrue(report['panel_ready']);self.assertEqual(report['plan']['automatic_estimate'],44)
        self.assertNotIn('SYNTHETIC_BOOTSTRAP',(self.out/'live-stage2-results.json').read_text())

    def test_setup_failure_does_not_start_network_or_claim_success(self):
        self.setup.side_effect=PermissionError('SYNTHETIC_PREFLIGHT_DENIED')
        self.run_main(owner_enrollment.confirmation_for(self.hash))
        self.start.assert_not_called();self.build.assert_not_called();self.browser.assert_not_called()
        report=json.loads((self.out/'live-stage2-results.json').read_text())
        self.assertFalse(report['registered']);self.assertEqual(report['status'],'stopped')

    def test_real_provider_failure_is_recorded_without_headers_or_payload(self):
        from app.sql_agent.conversational_agent import SYSTEM
        self.original_post.side_effect=ModelServiceError('OPENAI_AUTH_ERROR','SYNTHETIC_SECRET_ERROR_BODY',401)
        def model():
            OpenAIProvider._post_chat(None,'https://api.groq.com/openai/v1/chat/completions',
                {'Authorization':'SYNTHETIC_SECRET_HEADER'},dict(messages=[dict(role='system',content=SYSTEM),
                dict(role='user',content='CONVERSATION_REQUEST={}')]))
        self.acceptance.customer_chain.side_effect=model
        self.run_main(owner_enrollment.confirmation_for(self.hash))
        report=json.loads((self.out/'live-stage2-results.json').read_text())
        self.assertEqual(report['status'],'partial_with_errors');self.assertEqual(report['model_responses'],0)
        self.assertEqual(report['provider_outcomes'][0]['http_status'],401)
        self.acceptance.sales.assert_called_once()  # Independent path continues; no fabricated answer.
        body=(self.out/'live-stage2-results.json').read_text()
        self.assertNotIn('SYNTHETIC_SECRET_ERROR_BODY',body);self.assertNotIn('SYNTHETIC_SECRET_HEADER',body)
        self.browser.assert_not_called()


if __name__=='__main__':unittest.main()
