"""Current-message GENERAL_CHAT through real HTTP/service/adapter; no network."""
import json
import unittest
from dataclasses import replace,dataclass
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_sql_agent_catalog_questions as fixture
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.providers.openai import OpenAIProvider
from app.providers.base import ModelServiceError
from app.core.auth import Principal
_REAL_REQUIRE=fixture.catalog.require_pilot_data_access


class GeneralChat(fixture.old.support.OfflineFixture,unittest.TestCase):
    def setUp(self):
        super().setUp()
        original=fixture.catalog.get_active_sources()
        grant=fixture.catalog.PersonalSqlGrant('LunaGroup_MSCRM',original.catalog_version,
            tuple((f"{s['schema']}.{s['physical_name']}",tuple(s['columns'])) for s in original.sources.values()),
            datetime.now(timezone.utc)+timedelta(minutes=20))
        @dataclass(frozen=True)
        class Owner(Principal):
            sql_grant:object=None
            general_chat_enabled:bool=True
            catalog_questions:bool=True
            week_start:int=5
        self.principal=Owner('general-fixture','general-fixture','local_owner_session',grant)
        self.app.dependency_overrides[fixture.old.get_authorized_principal]=lambda:self.principal
        self.profile=dict(id='groq-fixture',provider='custom',model='fixture-model',api_key='SYNTHETIC_CREDENTIAL',
            base_url='https://api.groq.com/openai/v1')
        factory=Mock()
        factory.create_from_profile.side_effect=lambda p:OpenAIProvider(self.agent._settings,model=p['model'],
            api_key=p['api_key'],base_url=p['base_url'],provider_name=p['provider'])
        self.policy=OwnerProviderFactory(self.agent._settings,self.profile,factory=factory,catalog_snapshot=original,max_calls=None)
        self.agent._profile_factory=self.policy
        self.post=patch.object(OpenAIProvider,'_post_chat',return_value={'choices':[{'message':{'content':'راهنمای عمومی ساختگی درباره Dynamics.'},'finish_reason':'stop'}],
            'model':'fixture-model','usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}}).start()
        # The transport boundary is synthetic in both modes. Existing payload
        # assertions observe the same spy, while the real stream parser,
        # routing, context and finalization run unchanged.
        def synthetic_stream(url,headers,payload,**kw):
            data=self.post(url,headers,payload,timeout=kw.get('timeout_seconds',60))
            choice=(data.get('choices') or [{}])[0]
            yield dict(model=data.get('model','fixture-model'),choices=[dict(delta=dict(content=(choice.get('message') or {}).get('content','')),finish_reason=None)])
            yield dict(choices=[dict(delta={},finish_reason=choice.get('finish_reason'))],usage=data.get('usage'))
            yield None
        self.stream_transport_patch=patch.object(OpenAIProvider,'_post_chat_stream',side_effect=synthetic_stream)
        self.stream_transport_patch.start()
        self.addCleanup(patch.stopall)

    def turn(self,q,stream=False,session=None):
        _,r,events=self.ask(question=q,stream=stream,session_id=session)
        if stream:
            self.assertEqual(sum(e['type']=='done' for e in events),1)
            self.assertEqual(events[-1]['status'],r['meta']['status'])
        return r,events

    def test_open_incident_list_uses_owner_cap_and_reports_total(self):
        import sqlite3
        from sqlglot import parse_one
        from app.core.config import OWNER_SQL_MAX_ROWS
        from app.sql_agent.executor import ExecutionResult
        from app.sql_agent.owner_tools import semantic_read

        snapshot = self.policy.catalog_snapshot
        settings = self.agent._settings.model_copy(update={'sql_agent_max_rows': OWNER_SQL_MAX_ROWS})
        fields = snapshot.sources['incident']['columns']
        plan = dict(entity='incident', status='open', name=None, role='none',
                    priority='preserve', reference='none', date_period='none', sort='none',
                    operation='list', limit=None)

        for open_count, requested in ((12, None), (50, None), (57, None), (12, 3)):
            with self.subTest(open_count=open_count, requested=requested), sqlite3.connect(':memory:') as db:
                db.execute("ATTACH DATABASE ':memory:' AS dbo")
                db.execute('CREATE TABLE dbo.Incident (' + ','.join(f'[{col}]' for col in fields) + ')')
                db.executemany(
                    'INSERT INTO dbo.Incident (IncidentId, TicketNumber, StateCode, CreatedOn) VALUES (?,?,?,?)',
                    [(i, f'T-{i}', 0 if i <= open_count else 1, i) for i in range(1, open_count + 3)],
                )

                def execute(sql, params=None):
                    self.assertEqual(tuple(params), (0,))
                    tree = parse_one(sql, read='tsql')
                    cursor = db.execute(tree.sql(dialect='sqlite'), params)
                    columns = [col[0] for col in cursor.description]
                    rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
                    return ExecutionResult(True, columns, rows, False, '', 1)

                self.executor.execute.side_effect = execute
                listed, _ = semantic_read(dict(plan, limit=requested), {}, snapshot, settings, self.executor, 'offline-list')
                counted, _ = semantic_read(dict(plan, operation='count'), {}, snapshot, settings, self.executor, 'offline-count')
                rows = listed['table']['rows']
                shown = min(open_count, requested or OWNER_SQL_MAX_ROWS)
                self.assertEqual(counted['table']['rows'], [{'total_count': open_count}])
                self.assertEqual([row['TicketNumber'] for row in rows],
                                 [f'T-{i}' for i in range(open_count, open_count - shown, -1)])
                self.assertTrue(all('_full_count' not in row for row in rows))
                note = (f'{shown} مورد از {open_count}' if shown < open_count
                        else f'همهٔ {open_count} مورد نمایش داده شد.')
                self.assertEqual(listed['table']['footnote'], note)
                self.assertIn(note, listed['answer'])

    def test_reported_failure_and_related_general_forms_call_real_adapter_in_both_transports(self):
        cases=('داینامیکس را توضیح بده','Microsoft Dynamics 365 چیست؟','Incident در Dynamics چه کاربردی دارد؟',
            'فرق سرنخ و فرصت فروش چیست؟','چطور معمولاً یک تیکت را در CRM پیگیری می‌کنند؟',
            'سلام','سلام، حالت چطوره؟','درباره مدیریت ارتباط با مشتری یک پاراگراف بنویس',
            'کاربرد فعالیت‌ها در CRM را به زبان ساده شرح بده','تفاوت حساب و مخاطب در Dynamics را بیان کن')
        for q in cases:
            for stream in (False,True):
                with self.subTest(q=q,stream=stream):
                    self.post.reset_mock();self.reset_spies()
                    r,events=self.turn(q,stream)
                    self.assertEqual(r['meta']['status'],'done',r)
                    self.assertEqual(r['meta']['route'],'GENERAL_CHAT')
                    self.assertEqual(r['meta']['intent'],'GENERAL')
                    self.assertIs(r['meta']['query_executed'],False)
                    self.post.assert_called_once();self.executor.execute.assert_not_called()
                    self.provider.generate.assert_not_called()
                    self.assertEqual(len(self.service._sessions.get(r['session_id'])),2)
                    self.assertEqual(r['meta']['llm_calls'],1)

    def test_general_does_not_load_sql_snapshot_or_send_context_and_keeps_current_text(self):
        first,_=self.turn('تعداد تیکت‌های شرکت نمونه')
        sid=first['session_id']
        sentinels=['CRM_ROW_SENTINEL','HISTORY_SENTINEL','NAME_SENTINEL','00000000-0000-0000-0000-000000000987','RAW_DB_ERROR_SENTINEL']
        for s in sentinels:self.service._sessions.append(sid,'assistant',s)
        context=self.service._sessions.get_conversation_context(sid) or {}
        context['semantic_pending']=dict(slot='role',name='NAME_SENTINEL',question='تعداد تیکتهای NAME_SENTINEL',catalog_version=fixture.catalog.get_active_sources().catalog_version)
        self.service._sessions.commit_context(sid,context,self.service._sessions.current_version(sid))
        q='برای یادگیری Dynamics یک راهنما بنویس؛ CURRENT_MESSAGE_SENTINEL'
        with patch.object(self.service,'_sql_agent_sources',side_effect=AssertionError('No schema for general')):
            r,_=self.turn(q,session=sid)
        self.assertEqual(r['meta']['status'],'done',r)
        payload=self.post.call_args.args[2]
        self.assertEqual([m['role'] for m in payload['messages']],['system','user'])
        self.assertEqual(payload['messages'][-1]['content'],q)
        for s in sentinels:self.assertNotIn(s,repr(payload))
        self.assertFalse(self.service._sessions.get_conversation_context(sid).get('semantic_pending'))
        self.executor.execute.assert_not_called()

    def test_mixed_data_ambiguity_and_role_fragments_never_egress_as_general(self):
        for q in ('Opportunity را توضیح بده و فرصت‌های شرکت نمونه را هم نشان بده.',
                  'تیکت را توضیح بده و آخرین پنج تیکت باز را نشان بده',
                  'وضعیت تیکت را بگو','مالک','این مشتری چند تیکت دارد؟',
                  'سلام، تیکت‌های شرکت نمونه چندتاست؟','تیکت‌های دیروز را توضیح بده',
                  'تیکت‌های باز را توضیح بده','منابع شرکت ما را توضیح بده'):
            for stream in (False,True):
                with self.subTest(q=q,stream=stream):
                    self.post.reset_mock();self.reset_spies()
                    r,_=self.turn(q,stream)
                    self.assertNotEqual(r['meta'].get('route'),'GENERAL_CHAT',r)
                    self.post.assert_not_called()

    def test_expired_sql_authorization_does_not_block_general_or_admit_data(self):
        self.principal=replace(self.principal,sql_grant=replace(self.principal.sql_grant,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
        r,_=self.turn('داینامیکس را توضیح بده')
        self.assertEqual(r['meta']['status'],'done',r)
        self.post.reset_mock()
        with patch.object(fixture.catalog,'require_pilot_data_access',side_effect=_REAL_REQUIRE):
            r,_=self.turn('چند تیکت باز داریم؟')
        self.assertNotEqual(r['meta']['status'],'done',r)
        self.assertEqual(r['meta']['reason'],'sql_authorization_expired')
        self.post.assert_not_called();self.executor.execute.assert_not_called()

    def test_errors_timeouts_and_cancel_have_no_success_or_history(self):
        for code,status in [('OPENAI_TIMEOUT','timeout'),('OPENAI_QUOTA','generation_failed')]:
            for stream in (False,True):
                with self.subTest(code=code,stream=stream):
                    self.post.side_effect=ModelServiceError(code,'SYNTHETIC_RAW_ERROR_MUST_NOT_ESCAPE')
                    r,_=self.turn('داینامیکس را توضیح بده',stream)
                    self.assertEqual(r['meta']['status'],status,r)
                    self.assertNotIn('SYNTHETIC_RAW_ERROR_MUST_NOT_ESCAPE',str(r))
                    self.assertEqual(self.service._sessions.get(r['session_id']),[])
                    self.executor.execute.assert_not_called()

    def test_general_payload_guard_cannot_accept_schema_history_or_another_message(self):
        from app.services.current_message_intent import GENERAL_SYSTEM_PROMPT
        q='داینامیکس را توضیح بده'
        provider=self.policy.create_general(q)
        for prompt,kw in [(q,dict(system='SCHEMA_SENTINEL')),
                          (q,dict(system=GENERAL_SYSTEM_PROMPT,history=['HISTORY_SENTINEL'])),
                          ('CRM_ROW_SENTINEL',dict(system=GENERAL_SYSTEM_PROMPT))]:
            with self.assertRaises(ModelServiceError):provider.generate(prompt,**kw)
        self.post.assert_not_called()
        with self.assertRaises(ModelServiceError):self.policy.create_from_profile(self.profile).generate(q,system='schema',json_mode=True)
        self.post.assert_not_called()

    def test_sql_validation_and_execution_failure_never_fall_back_to_general(self):
        from app.sql_agent.executor import ExecutionResult
        self.policy.factory.create_from_profile=Mock(return_value=self.provider)
        self.provider.generate.side_effect=self.generate
        for stream in (False,True):
            for valid in (False,True):
                self.reset_spies(['SELECT TOP 2 FullName FROM dbo.Contact'+(' WHERE StateCode=0' if valid else '')+' ORDER BY ContactId'])
                self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(False,[],[],False,'RAW_DB_ERROR_SENTINEL',1)
                r,_=self.turn('فهرست اشخاص فعال',stream)
                self.assertNotEqual(r['meta']['status'],'done',r)
                self.assertNotEqual(r['meta'].get('route'),'GENERAL_CHAT')
                self.post.assert_not_called()
                self.assertNotIn('RAW_DB_ERROR_SENTINEL',str(r))

    def test_stream_cancel_discards_generation_without_history_or_sql(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered=Event();release=Event()
        response={'choices':[{'message':{'content':'پاسخ عمومی ساختگی'},'finish_reason':'stop'}]}
        def delayed(*a,**kw):
            entered.set();self.assertTrue(release.wait(4));return response
        self.post.side_effect=delayed
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.ask,question='داینامیکس را توضیح بده',stream=True,request_id='general-cancel-fixture')
            try:
                self.assertTrue(entered.wait(4))
                cancelled=self.client.post('/api/chat/stream/general-cancel-fixture/cancel')
                self.assertEqual(cancelled.status_code,200,cancelled.text)
            finally:release.set()
            _,r,events=future.result(timeout=5)
        self.assertEqual(r['meta']['status'],'cancelled',r)
        self.assertTrue(events[-1]['cancelled'])
        self.assertEqual(self.service._sessions.get(r['session_id']),[])
        self.executor.execute.assert_not_called()

    def test_two_sessions_keep_current_messages_and_payloads_isolated(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier=Barrier(2);payloads=[]
        def respond(url,headers,payload,**kw):
            payloads.append(payload['messages']);barrier.wait(timeout=5)
            return {'choices':[{'message':{'content':'پاسخ عمومی ساختگی'},'finish_reason':'stop'}]}
        self.post.side_effect=respond
        questions=['داینامیکس را توضیح بده؛ CURRENT_A','Incident در Dynamics چه کاربردی دارد؟ CURRENT_B']
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda q:self.turn(q),questions))
        self.assertEqual({m[-1]['content'] for m in payloads},set(questions))
        self.assertNotEqual(results[0][0]['session_id'],results[1][0]['session_id'])
        for q,(r,_) in zip(questions,results):
            self.assertEqual(r['meta']['status'],'done',r)
            history=self.service._sessions.get(r['session_id'])
            self.assertEqual(len(history),2);self.assertEqual(history[0]['content'],q)
        self.executor.execute.assert_not_called()

    def test_general_history_storage_failure_is_atomic_and_not_success(self):
        for stream in (False,True):
            with patch.object(self.service._sessions,'append_exchange',side_effect=RuntimeError('STORAGE_PRIVATE_SENTINEL')):
                r,_=self.turn('سلام',stream)
            self.assertEqual(r['meta']['status'],'pipeline_failed',r)
            self.assertEqual(self.service._sessions.get(r['session_id']),[])
            self.assertNotIn('STORAGE_PRIVATE_SENTINEL',str(r))

    def test_user_written_general_content_is_allowed_without_automatic_context(self):
        q='درباره Dynamics برای سناریوی NAME_WRITTEN_BY_USER یک توضیح بنویس'
        r,_=self.turn(q)
        self.assertEqual(r['meta']['status'],'done',r)
        messages=self.post.call_args.args[2]['messages']
        self.assertEqual(messages[-1]['content'],q)
        self.assertEqual(len(messages),2)

    def test_general_does_not_depend_on_selected_sql_model_discovery(self):
        import app.api.chat as api
        from app.services.model_registry import ModelRegistry
        self.agent._settings.pilot_dynamic_local_models=True
        self.app.dependency_overrides[api.get_settings]=lambda:self.agent._settings
        with patch.object(ModelRegistry,'installed_models',side_effect=ModelServiceError('MODEL_SERVICE_UNAVAILABLE','synthetic offline')) as discover:
            for stream in (False,True):
                result,_=self.turn('داینامیکس را توضیح بده',stream)
                self.assertEqual(result.get('meta',{}).get('status'),'done',result)
                self.assertEqual(result['model'],self.profile['model'])
        discover.assert_not_called()

    def test_default_general_budget_is_separate_from_short_sql_default(self):
        original=self.agent._settings.default_max_tokens
        self.assertEqual(original,300)
        for stream in (False,True):
            self.post.reset_mock();self.reset_spies()
            r,_=self.turn('داینامیکس را توضیح بده',stream)
            self.assertEqual(r['meta']['status'],'done',r)
            payload=self.post.call_args.args[2]
            self.assertEqual(payload.get('max_tokens') or payload.get('max_completion_tokens'),2048)
            self.assertEqual(self.agent._settings.default_max_tokens,original)
            self.executor.execute.assert_not_called()
            explicit=self.client.post('/api/chat/stream' if stream else '/api/chat',json={
                'question':'داینامیکس را توضیح بده','provider_mode':'local','model':'ModelA:1','date_filter':'all','max_tokens':128})
            self.assertEqual(explicit.status_code,200)
            payload=self.post.call_args.args[2]
            self.assertEqual(payload.get('max_tokens') or payload.get('max_completion_tokens'),128)

    def test_truncated_general_is_not_success_or_success_history(self):
        self.post.return_value={'choices':[{'message':{'content':'راهنمای ساختگی ناتمام | ستون'},'finish_reason':'length'}],
            'model':'fixture-model','usage':{'prompt_tokens':187,'completion_tokens':300,'total_tokens':487,
                'completion_tokens_details':{'reasoning_tokens':129}}}
        for reason in ('length','content_filter',None):
            self.post.return_value['choices'][0]['finish_reason']=reason
            for stream in (False,True):
                with self.subTest(reason=reason,stream=stream):
                    self.post.reset_mock();self.reset_spies()
                    r,events=self.turn('داینامیکس را توضیح بده',stream)
                    answer=''.join(e.get('content','') for e in events if e.get('type')=='chunk') if stream else r['answer']
                    if reason=='length':
                        # New explicit owner contract: visible incomplete,
                        # persisted as incomplete for user-requested continuation.
                        self.assertEqual(r['meta']['status'],'incomplete',r)
                        self.assertTrue(r['meta']['can_continue'])
                        self.assertEqual(self.service._sessions.get(r['session_id'])[-1]['meta']['status'],'incomplete')
                    else:
                        self.assertEqual(r['meta']['status'],'generation_failed',r)
                        self.assertEqual(r['meta']['code'],'GENERAL_OUTPUT_INCOMPLETE')
                        self.assertNotIn('راهنمای ساختگی ناتمام',answer)
                        self.assertEqual(self.service._sessions.get(r['session_id']),[])
                    self.post.assert_called_once();self.executor.execute.assert_not_called()

    def test_expired_sql_launcher_builds_general_session_without_connect_or_renewal(self):
        from pathlib import Path
        import tempfile
        from app.sql_agent import owner_runtime as runtime
        from app.core.container import get_container
        from app.core import config as core_config
        import app.services.hybrid_router as hybrid
        import app.services.cloud_connection as connections
        from app.sql_agent import owner_models,owner_provider
        import app.services.chat_service as chat_module
        past=datetime.now(timezone.utc)-timedelta(minutes=1)
        settings=self.agent._settings.model_copy(update={'sql_driver':'synthetic-driver'})
        original=fixture.catalog.get_active_sources()
        cfg=dict(authorized_until=past.isoformat(),profile_owner='general-fixture:general-fixture',
            profile_hash=runtime.fingerprint(json.dumps(self.profile,sort_keys=True)),
            dsn_hash=runtime.fingerprint(settings.sql_agent_readonly_dsn),scope_hash='scope-fixture')
        with patch.object(runtime,'config_path',return_value=Path(tempfile.gettempdir())/'synthetic-owner.json'),\
             patch.object(runtime,'load_config',return_value=cfg),patch.object(runtime,'scope_fingerprint',return_value='scope-fixture'),\
             patch.object(runtime,'existing_profile',return_value=('general-fixture:general-fixture',self.profile)),\
             patch.object(core_config,'get_settings',return_value=settings),\
             patch.object(runtime.OwnerReadOnlyClient,'_connect',side_effect=AssertionError('Expired SQL must not connect')) as connect,\
             patch.object(hybrid,'HybridRouter',return_value=self.service._router),\
             patch.object(connections,'CloudConnectionStore') as store,\
             patch.object(owner_models,'model_choices',return_value=([self.profile],'')),\
             patch.object(owner_provider,'OwnerProviderFactory',return_value=self.policy),\
             patch.object(chat_module,'ChatService',return_value=self.service):
            store.return_value._read_state.return_value={'consent_given':False}
            app=runtime.build_runtime(18002)
        connect.assert_not_called()
        self.assertEqual(app.state.owner_sessions.principal.sql_grant.expires_at,past)
        self.assertGreater(app.state.owner_sessions.expires_at,datetime.now(timezone.utc))
        self.assertTrue(app.state.owner_sessions.principal.general_chat_enabled)
        self.assertEqual(cfg['authorized_until'],past.isoformat())
        self.assertEqual(app.dependency_overrides[get_container]().chat_service._sql_agent()._executor._client._expires_at,past)


class GeneralRoleData(unittest.TestCase):
    import test_sql_agent_role_continuation as role_fixture
    execute=role_fixture.RoleContinuation.execute
    turn=role_fixture.RoleContinuation.turn
    def setUp(self):
        self.role_fixture.RoleContinuation.setUp(self)
        self.principal.general_chat_enabled=True

    def test_structured_name_choice_has_precedence_over_concept_words(self):
        self.db_fixture.execute('UPDATE dbo.Incident SET OwnerIdName=?',('راهنما نمونه',))
        self.db_fixture.execute('UPDATE dbo.SystemUser SET FullName=?',('راهنما نمونه',))
        for stream in (False,True):
            self.calls.clear()
            first=self.turn('تعداد تیکت‌های باز خانم نمونه',stream)
            second=self.turn('مالک',stream,first['session_id'])
            self.assertEqual(second['meta']['name_options'],['راهنما نمونه'])
            third=self.turn('راهنما نمونه',stream,first['session_id'])
            self.assertEqual(third['meta']['status'],'done',third)
            self.assertEqual(third['table']['rows'],[{'total_count':3}])
            self.assertEqual(len(self.calls),4)
            self.provider.assert_not_called();self.agent.answer.assert_not_called()
            replay=self.turn('راهنما نمونه',stream,first['session_id'])
            self.assertEqual(replay['meta']['status'],'clarify',replay)
            self.assertEqual(replay['meta']['reason'],'selection_no_longer_pending')
            self.assertEqual(len(self.calls),4)

    def test_mixed_topic_does_not_consume_the_old_role_later(self):
        first=self.turn('تعداد تیکت‌های نمونه الف')
        mixed=self.turn('Opportunity را توضیح بده و فرصت‌های شرکت نمونه را نشان بده',session=first['session_id'])
        self.assertEqual(mixed['meta']['status'],'clarify')
        last=self.turn('مالک',session=first['session_id'])
        self.assertEqual(last['meta']['reason'],'role_without_question')
        self.assertEqual(self.calls,[])
        self.provider.assert_not_called();self.agent.answer.assert_not_called()


if __name__=='__main__':unittest.main()
