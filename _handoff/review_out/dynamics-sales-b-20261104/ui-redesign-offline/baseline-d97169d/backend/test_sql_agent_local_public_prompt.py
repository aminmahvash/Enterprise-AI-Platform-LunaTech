"""P3 admission uses real routing/generation/AST with fake external boundaries."""
import json
import unittest
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import test_sql_agent_finding_a as support
from app.core.auth import get_authorized_principal
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.providers.base import ModelServiceError
from unittest.mock import Mock, patch
from concurrent.futures import ThreadPoolExecutor


class PublicPrompt(support.OfflineFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        snapshot=catalog.get_active_sources()
        grant=catalog.PersonalSqlGrant('LunaGroup_MSCRM',snapshot.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in snapshot.sources.values()),
            datetime.now(timezone.utc)+timedelta(minutes=15))
        self.principal=SimpleNamespace(user_id='fixture',organization_id='fixture',sql_grant=grant,
            auth_source='local_owner_session',week_start=5,pair_key=lambda:'fixture:fixture')
        self.app.dependency_overrides[get_authorized_principal]=lambda:self.principal
        self.q='تعداد تیکتهای باز به تفکیک StateCode'
        self.sql='SELECT StateCode, COUNT_BIG(IncidentId) AS total_count FROM dbo.Incident WHERE StateCode=0 GROUP BY StateCode'

    def test_public_question_reaches_real_generation_and_local_formatter(self):
        for stream in (False,True):
            self.reset_spies([self.sql])
            self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['StateCode','total_count'],[{'StateCode':0,'total_count':3}],False,'',1)
            result,answer,events=self.visible(self.q,stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(self.provider.generate.call_count,1)
            self.assertEqual(self.executor.execute.call_count,1)
            self.assertEqual(result['meta']['llm_calls'],1)
            self.assertEqual(result['meta']['data_reads'],1)
            history=self.service._sessions.get(result['session_id'])
            self.assertEqual([m['role'] for m in history],['user','assistant'])
            self.assertEqual(history[-1]['content'],answer)
            if events:self.assertEqual(events[-1]['status'],'done')

    def test_unknown_question_and_added_literals_never_gain_egress(self):
        for question in (self.q+' برای شرکت نمونه','تعداد تیکتهای باز به تفکیک StateCode شرکت «نمونه»',
                         'اشخاص فعال را نشان بده',self.q+'\nSYNTHETIC_PRIVATE_NOTE',self.q+'\u200b'):
            for stream in (False,True):
                self.reset_spies([self.sql])
                result,answer,events=self.visible(question,stream)
                self.assertIn(result['meta']['status'],('unsupported','clarify'),result)
                self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()

    def test_model_cannot_remove_open_constraint(self):
        for stream in (False,True):
            self.reset_spies([self.sql.replace(' WHERE StateCode=0','')])
            result,answer,events=self.visible(self.q,stream)
            self.assertEqual(result['meta']['status'],'validation_rejected',result)
            self.provider.generate.assert_called_once();self.executor.execute.assert_not_called()

    def test_history_results_and_raw_repair_error_are_never_in_prompt(self):
        self.reset_spies([self.sql,self.sql])
        self.executor.execute.side_effect=[ExecutionResult(False,[],[],False,'SYNTHETIC_RAW_DB_SECRET',0),
            ExecutionResult(True,['StateCode','total_count'],[{'StateCode':0,'total_count':3}],False,'',1)]
        first,answer,events=self.visible('سلام',False)
        sid=first['session_id']
        self.service._sessions.append(sid,'assistant','SYNTHETIC_CRM_ROW_SENTINEL')
        _,result,events=self.ask(question=self.q,session_id=sid)
        self.assertEqual(result['meta']['status'],'done',result)
        self.assertEqual(self.provider.generate.call_count,2)
        self.assertEqual(self.executor.execute.call_count,2)
        payload=repr(self.provider.generate.call_args_list)
        self.assertNotIn('SYNTHETIC_CRM_ROW_SENTINEL',payload)
        self.assertNotIn('SYNTHETIC_RAW_DB_SECRET',payload)

    def test_profile_uses_the_local_egress_policy_in_real_agent(self):
        profile={'id':'fixture','provider':'custom','model':'ModelA:1'}
        factory=Mock();factory.create_from_profile.return_value=self.provider
        policy=OwnerProviderFactory(self.agent._settings,profile,factory=factory)
        self.agent._profile_factory=policy
        self.reset_spies([self.sql])
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['StateCode','total_count'],[{'StateCode':0,'total_count':3}],False,'',1)
        with patch.object(self.agent._settings,'sql_agent_cloud_schema_approved',True):
            result=self.agent.answer(self.q,connection_profile=profile,snapshot=catalog.get_active_sources())
        self.assertEqual(result['meta']['status'],'done',result)
        self.assertEqual(policy.metrics()['provider_calls'],1)
        self.assertEqual(self.executor.execute.call_count,1)


class ProviderPolicy(unittest.TestCase):
    def setUp(self):
        self.profile={'id':'fixture','provider':'custom','model':'fixture-model'}
        self.delegate=Mock(name='external-provider-boundary');self.delegate.model='fixture-model'
        self.factory=Mock();self.factory.create_from_profile.return_value=self.delegate
        self.policy=OwnerProviderFactory(SimpleNamespace(),self.profile,factory=self.factory)
        self.provider=self.policy.create_from_profile(self.profile)
        self.q='تعداد تیکتهای باز به تفکیک StateCode'
        self.kwargs={'system':'Synthetic approved schema only','json_mode':True,'max_tokens':400,'timeout_seconds':5}

    def test_public_only_no_history_or_repair_payload(self):
        self.provider.generate(self.q,**self.kwargs)
        for prompt,kwargs in ((self.q,{**self.kwargs,'history':['SYNTHETIC_ROW']}),
                              ('repair SQL with SYNTHETIC_ROW',self.kwargs)):
            with self.assertRaises(ModelServiceError):self.provider.generate(prompt,**kwargs)
        self.assertEqual(self.delegate.generate.call_count,1)
        self.assertEqual(self.policy.metrics()['blocked_payloads'],2)

    def test_changed_profile_never_selects_another_provider(self):
        self.factory.create_from_profile.reset_mock()
        with self.assertRaises(ModelServiceError):self.policy.create_from_profile({**self.profile,'model':'other'})
        self.factory.create_from_profile.assert_not_called()

    def test_concurrent_call_budget_cannot_exceed_five(self):
        def attempt(_):
            try:self.provider.generate(self.q,**self.kwargs);return True
            except ModelServiceError:return False
        with ThreadPoolExecutor(8) as pool:accepted=list(pool.map(attempt,range(16)))
        self.assertEqual(sum(accepted),5)
        self.assertEqual(self.delegate.generate.call_count,5)
        self.assertEqual(self.policy.metrics()['provider_calls'],5)


if __name__=='__main__':unittest.main()
