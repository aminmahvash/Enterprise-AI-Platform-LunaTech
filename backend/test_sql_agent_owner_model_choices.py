"""Existing model choices retain server validation and the same egress guard."""
import unittest
from unittest.mock import Mock
import test_sql_agent_catalog_questions as fixture
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.sql_agent.catalog import get_active_sources
from app.providers.base import ModelServiceError


class ModelChoices(unittest.TestCase):
    def setUp(self):
        self.primary=dict(id='groq-fixture',provider='custom',model='fixture-groq',api_key='SYNTHETIC_KEY',base_url='https://api.groq.com/openai/v1')
        self.local=dict(id='local-fixture',provider='local',model='fixture-local:1',base_url='http://127.0.0.1:11434')
        self.factory=Mock()
        from app.core.config import Settings
        self.settings=Settings(_env_file=None)

    def test_explicit_choices_are_pinned_and_unknown_or_modified_profiles_fail(self):
        policy=OwnerProviderFactory(self.settings,self.primary,factory=self.factory,profiles=[self.local])
        self.assertEqual(policy.select_profile('local','fixture-local:1'),self.local)
        self.assertEqual(policy.select_profile('custom','fixture-groq'),self.primary)
        for p,m in [('local','uninstalled'),('anthropic','unapproved'),('custom','fixture-local:1')]:
            with self.assertRaises(ModelServiceError):policy.select_profile(p,m)
        with self.assertRaises(ModelServiceError):policy.create_from_profile({**self.local,'base_url':'https://evil.invalid'})

    def test_local_choice_receives_only_structural_contract_and_never_history(self):
        policy=OwnerProviderFactory(self.settings,self.primary,factory=self.factory,profiles=[self.local],catalog_snapshot=get_active_sources())
        provider=policy.create_from_profile(self.local)
        provider.generate('فهرست اشخاص فعال',system='approved schema',json_mode=True)
        sent=self.factory.create_from_profile.return_value.generate.call_args.args[0]
        self.assertTrue(sent.startswith('CATALOG_REQUEST='))
        self.assertNotIn('فهرست اشخاص فعال',sent)
        with self.assertRaises(ModelServiceError):provider.generate('فهرست اشخاص فعال',system='schema',json_mode=True,history=['PRIVATE_FIXTURE'])
        self.assertEqual(self.factory.create_from_profile.return_value.generate.call_count,1)

    def test_discovery_uses_only_existing_authorized_profiles_and_installed_local_tags(self):
        from app.sql_agent.owner_models import model_choices
        registry=Mock();registry.installed_models.return_value={'fixture-local:1':{'name':'fixture-local:1','capabilities':['completion']},
            'fixture-embedding':{'name':'fixture-embedding','capabilities':['embedding']}}
        choices,notice=model_choices(self.settings,self.primary,[self.primary,
            dict(id='bad',provider='custom',model='bad',base_url='https://evil.invalid',api_key='SYNTHETIC'),
            dict(id='off',provider='custom',model='off',base_url='https://api.groq.com/openai/v1',enabled=False)],registry)
        self.assertEqual({p['model'] for p in choices},{'fixture-groq','fixture-local:1'})
        self.assertEqual(choices[0],self.primary)
        self.assertEqual(notice,'')
        registry.installed_models.assert_called_once()

    def test_failed_local_discovery_does_not_remove_primary_or_claim_local_ready(self):
        from app.sql_agent.owner_models import model_choices
        registry=Mock();registry.installed_models.side_effect=ModelServiceError('MODEL_SERVICE_UNAVAILABLE','fixture')
        choices,notice=model_choices(self.settings,self.primary,[],registry)
        self.assertEqual(choices,[self.primary]);self.assertTrue(notice)

    def test_selected_local_model_runs_the_real_agent_with_the_guarded_contract(self):
        case=fixture.CatalogQuestions(methodName='runTest');case.setUp();self.addCleanup(case.doCleanups)
        local={**self.local,'model':'ModelA:1'}
        factory=Mock();factory.create_from_profile.return_value=case.provider
        policy=OwnerProviderFactory(case.agent._settings,self.primary,factory=factory,profiles=[local],catalog_snapshot=get_active_sources())
        case.agent._profile_factory=policy
        from app.sql_agent.executor import ExecutionResult
        for stream in (False,True):
            case.reset_spies(['SELECT TOP 2 FullName FROM dbo.Contact WHERE StateCode=0 ORDER BY ContactId'])
            case.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['FullName'],[{'FullName':'مخاطب نمونه'}],False,'',1)
            r,answer,events=case.visible('فهرست اشخاص فعال',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(case.provider.generate.call_count,1)
            self.assertEqual(case.executor.execute.call_count,1)
            self.assertTrue(case.provider.generate.call_args.args[0].startswith('CATALOG_REQUEST='))
            self.assertEqual(factory.create_from_profile.call_args.args[0],local)
            self.assertEqual(len(case.service._sessions.get(r['session_id'])),2)

    def test_multiple_choices_still_require_real_session_and_reject_unknown_before_data(self):
        import test_sql_agent_local_owner_session as sessions
        from fastapi.testclient import TestClient
        from app.sql_agent.owner_session import create_session_app
        from datetime import timedelta
        case=sessions.SessionApi(methodName='runTest');case.setUp();self.addCleanup(case.doCleanups)
        case.client.close()
        extra={**self.primary,'model':'fixture-groq'}
        case.container.owner_profiles=[case.profile,extra]
        app=create_session_app(case.settings,case.owner,case.container,case.profile,
            expires_at=case.now+timedelta(hours=1),clock=lambda:case.now)
        async def loopback(scope,receive,send):await app({**scope,'client':('127.0.0.1',51000)},receive,send)
        with TestClient(loopback,base_url=case.origin,headers={'Origin':case.origin},raise_server_exceptions=False) as client:
            self.assertEqual(client.get('/api/local-pilot').status_code,401)
            self.assertEqual(client.post('/api/chat',json=case.payload).status_code,401)
            token=app.state.owner_sessions.issue_bootstrap()
            self.assertEqual(client.post('/api/local-owner/bootstrap',json={'bootstrap':token}).status_code,200)
            info=client.get('/api/local-pilot');self.assertEqual(info.status_code,200)
            self.assertEqual(len(info.json()['model_choices']),2)
            self.assertNotIn('SYNTHETIC_KEY',info.text)
            case.read.reset_mock()
            for path in ('/api/chat','/api/chat/stream'):
                r=client.post(path,json={**case.payload,'model':'unknown'})
                self.assertEqual(r.status_code,400,r.text)
            case.assert_no_data()
            for path in ('/api/chat','/api/chat/stream'):
                r=client.post(path,json={**case.payload,'provider_mode':extra['provider'],'model':extra['model']})
                self.assertEqual(r.status_code,200,r.text)
                self.assertTrue('done' in r.text)
            self.assertEqual(len(case.calls),2)


if __name__=='__main__':unittest.main()
