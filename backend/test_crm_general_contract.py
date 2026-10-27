"""General CRM contract: real HTTP/dispatch/AST; synthetic provider and DB only."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crm_dispatch_contract as dispatch
import json
import sqlite3
import unittest
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import Mock, patch
from app.providers.base import ModelResponse
from app.sql_agent import catalog
from app.sql_agent.executor import ExecutionResult
from app.sql_agent.semantic_request import parse_request
import httpx
from app.providers.openai import OpenAIProvider


class GeneralCrmContract(unittest.TestCase):
    ask = dispatch.CrmDispatchContract.ask
    transport = dispatch.CrmDispatchContract.transport
    execute_fixture = dispatch.CrmDispatchContract.execute_fixture

    def setUp(self):
        dispatch.CrmDispatchContract.setUp(self)
        self.provider = Mock(name='synthetic_provider', model='fixture-model')
        self.provider.name = 'local'
        self.queries = []
        self.provider.generate.side_effect = self.generate
        p = patch.object(self.agent, '_provider', return_value=self.provider)
        p.start(); self.addCleanup(p.stop)
        self.calls = []
        self.executor.execute.side_effect = self.execute

    def generate(self, question, **kwargs):
        query = self.queries.pop(0)
        return ModelResponse(json.dumps(dict(intent='DATA', answer_type='count' if 'COUNT' in query else 'list',
            answer_fields=[], sql=[query], clarify=None)), provider='local', model='fixture-model')

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return ExecutionResult(True, ['n'], [{'n':7}], False, '', 1)

    def check_rejected(self, question, sql):
        for stream in (False, True):
            self.calls.clear(); self.queries = [sql]
            _, result, events = self.ask(question=question, stream=stream)
            self.assertEqual(result['meta']['status'], 'validation_rejected', result)
            self.assertEqual(self.calls, [])
            if stream:
                self.assertEqual(events[-1]['status'], 'validation_rejected')

    def test_account_cannot_execute_contact_count(self):
        self.check_rejected('تعداد مشتریان را بشمار', 'SELECT COUNT(*) AS n FROM dbo.Contact')

    def test_contact_status_predicate_cannot_disappear(self):
        self.check_rejected('تعداد اشخاص فعال را بشمار', 'SELECT COUNT(*) AS n FROM dbo.Contact')

    def test_account_prefix_predicate_cannot_disappear(self):
        self.check_rejected('مشتریان که نامشان با پ شروع می شود را فهرست کن',
                            'SELECT TOP 5 Name FROM dbo.Account ORDER BY AccountId')

    def test_contact_grouping_uses_snapshot_binding(self):
        initial = catalog.get_active_sources()
        sources = {k:dict(v) for k,v in initial.sources.items()}
        sources['contact']['crm_semantics'] = dict(sources['contact']['crm_semantics'], grouping_columns={'وضعیت':'StateCode'})
        snapshot = replace(initial, sources=sources)
        self.executor.execute.side_effect = lambda sql,params=None: ExecutionResult(True,['StateCode','n'],
            [{'StateCode':0,'n':2},{'StateCode':1,'n':3}],False,'',1)
        for stream in (False,True):
            self.queries = ['SELECT StateCode, COUNT(*) AS n FROM dbo.Contact GROUP BY StateCode']
            with patch.object(catalog,'get_active_sources',return_value=snapshot):
                _, result, _ = self.ask(question='تعداد اشخاص به تفکیک وضعیت',stream=stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(result['table']['rows'],[{'StateCode':0,'n':2},{'StateCode':1,'n':3}])

    def execute_all_sources_fixture(self, sql, params=None):
        import sqlglot
        from sqlglot import exp
        self.calls.append((sql,params))
        with sqlite3.connect(':memory:') as db:
            db.execute("ATTACH DATABASE ':memory:' AS dbo")
            for index,(key,spec) in enumerate(self.fixture_sources.items(),start=2):
                db.execute('CREATE TABLE dbo."'+spec['physical_name']+'" ('+','.join('"'+c+'"' for c in spec['columns'])+')')
                for i in range(index):
                    values={spec['id_column']:str(i),spec.get('semantic',{}).get('name_column',''): 'پگاه' if i==0 else 'نمونه '+str(i)}
                    for column in ('StateCode','StatusCode'):
                        if column in spec['columns']: values[column]=i%2
                    values={k:v for k,v in values.items() if k in spec['columns']}
                    db.execute('INSERT INTO dbo."'+spec['physical_name']+'" ('+','.join(values)+') VALUES ('+','.join('?' for _ in values)+')',tuple(values.values()))
            tree=sqlglot.parse_one(sql,read='tsql').transform(lambda n: exp.Literal.string(n.this) if isinstance(n,exp.National) else n)
            cursor=db.execute(tree.sql(dialect='sqlite'),params or [])
            columns=[c[0] for c in cursor.description]
            rows=[dict(zip(columns,r)) for r in cursor.fetchall()]
            return ExecutionResult(True,columns,rows,False,'',1)

    def test_each_independent_active_source_count_and_list_from_distinct_fixture(self):
        self.executor.execute.side_effect=self.execute_all_sources_fixture
        for index,(key,spec) in enumerate(self.fixture_sources.items(),start=2):
            if spec.get('parent_required'):continue
            label=spec['semantic']['aliases_fa'][0]
            for stream in (False,True):
                with self.subTest(entity=key,stream=stream):
                    self.queries=['SELECT COUNT(*) AS n FROM dbo.'+spec['physical_name']]
                    _,result,_=self.ask(question='تعداد کل '+label+' را بشمار',stream=stream)
                    self.assertEqual(result['meta']['status'],'done',result)
                    self.assertEqual(next(iter(result['table']['rows'][0].values())),index)
                    self.queries=['SELECT TOP 2 '+spec['id_column']+' FROM dbo.'+spec['physical_name']+' ORDER BY '+spec['id_column']]
                    _,result,_=self.ask(question='فهرست 2 '+label+' را نشان بده',stream=stream)
                    self.assertEqual(result['meta']['status'],'done',result)
                    self.assertEqual(len(result['table']['rows']),2)
                    self.assertIn(spec['physical_name'],self.calls[-1][0])

    def test_disabled_parent_relations_and_pending_entities_never_generate(self):
        for question in ('فهرست یادداشت‌ها','تعداد فعالیت‌ها','تعداد قراردادها','جمع مبلغ فاکتورها',
                         'برای مشتری الف تعداد و آخرین تیکت را بگو'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):
                    _,result,events=self.ask(question=question,stream=stream)
                    self.assertEqual(result['meta']['status'],'unsupported',result)
                    self.assertFalse(result['meta']['query_executed'])
                    if stream:self.assertEqual(events[-1]['status'],'unsupported')
        self.provider.generate.assert_not_called()
        self.assertEqual(self.calls,[])

    def test_role_clarification_continues_same_question_then_reports_disabled_relation(self):
        for stream in (False,True):
            _,first,_=self.ask(question='فرصت‌های باز نمونه',stream=stream)
            self.assertEqual(first['meta']['reason'],'role_ambiguous',first)
            sid=first['session_id']
            pending=self.service._sessions.get_conversation_context(sid)['semantic_pending']
            self.assertEqual(pending['question'],'فرصت‌های باز نمونه')
            _,second,events=self.ask(question='مالک',session_id=sid,stream=stream)
            self.assertEqual(second['meta']['status'],'unsupported',second)
            self.assertEqual(second['meta']['reason'],'relationship_unsupported')
            self.assertNotIn('semantic_pending',self.service._sessions.get_conversation_context(sid))
            if stream:self.assertEqual(events[-1]['status'],'unsupported')
        self.provider.generate.assert_not_called()
        self.assertEqual(self.calls,[])

    def test_role_continuation_as_record_name_preserves_status_and_unicode(self):
        for stream in (False,True):
            _,first,_=self.ask(question='فرصت‌های باز نمونه',stream=stream)
            self.queries=["SELECT TOP 2 Name FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name=N'نمونه' ORDER BY OpportunityId"]
            _,result,_=self.ask(question='نام رکورد',session_id=first['session_id'],stream=stream)
            self.assertEqual(result['meta']['status'],'done',result)
            prompt=self.provider.generate.call_args.args[0]
            self.assertIn('باز',prompt);self.assertIn('نمونه',prompt)
            self.assertIn('با نام',prompt)

    def test_group_dimension_continuation_and_topic_change_are_isolated(self):
        for stream in (False,True):
            _,first,_=self.ask(question='تعداد سرنخ‌ها به تفکیک ماه',stream=stream)
            self.assertEqual(first['meta']['status'],'clarify')
            self.queries=['SELECT StateCode, COUNT(*) AS n FROM dbo.LeadBase GROUP BY StateCode']
            # Unknown month is not silently replaced by an arbitrary code;
            # the user must ask a new, complete question in that case.
            _,new,_=self.ask(question='تعداد مشتریان را بشمار',stream=stream)
            self.assertEqual(new['meta']['status'],'validation_rejected')
            _,other,_=self.ask(question='مالک',stream=stream)
            self.assertFalse(other['meta']['query_executed'])

    def test_two_predicates_cannot_be_dropped_or_hidden_in_or_or_subquery(self):
        q='مشتریان فعال که نامشان با پ شروع می شود را فهرست کن'
        for sql in ("SELECT TOP 5 Name FROM dbo.Account WHERE Name LIKE N'پ%' ORDER BY AccountId",
                    'SELECT TOP 5 Name FROM dbo.Account WHERE StateCode=0 ORDER BY AccountId',
                    "SELECT TOP 5 Name FROM dbo.Account WHERE (StateCode=0 AND Name LIKE N'پ%') OR AccountId IS NOT NULL ORDER BY AccountId"):
            self.check_rejected(q,sql)
        self.executor.execute.side_effect=self.execute_all_sources_fixture
        for stream in (False,True):
            self.queries=["SELECT TOP 5 Name FROM dbo.Account WHERE StateCode=0 AND Name LIKE N'پ%' ORDER BY AccountId"]
            _,result,_=self.ask(question=q,stream=stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(result['table']['rows'],[{'Name':'پگاه'}])

    def test_generic_error_and_invalid_repair_never_become_zero(self):
        self.executor.execute.side_effect=lambda sql,params=None: ExecutionResult(False,[],[],False,'PRIVATE_DB_SENTINEL',1)
        for stream in (False,True):
            self.queries=['SELECT COUNT(*) AS n FROM dbo.Account','SELECT TOP 2 FullName FROM dbo.Contact ORDER BY ContactId']
            _,result,events=self.ask(question='تعداد مشتریان را بشمار',stream=stream)
            self.assertEqual(result['meta']['status'],'validation_rejected',result)
            self.assertIsNone(result['table'])
            self.assertEqual(self.service._sessions.get(result['session_id']),[])
            if stream:self.assertEqual(events[-1]['status'],'validation_rejected')

    def test_date_and_currency_do_not_acquire_invented_semantics(self):
        initial=catalog.get_active_sources()
        sources={k:dict(v) for k,v in initial.sources.items()}
        sources['opportunity']['semantic']=dict(sources['opportunity']['semantic'],amount_columns={'EstimatedValue':{'currency_basis':'unconfirmed'}})
        snapshot=replace(initial,sources=sources)
        with patch.object(catalog,'get_active_sources',return_value=snapshot):
            for stream in (False,True):
                for q in ('جمع مبلغ فرصت‌ها','فرصت‌های برنده در تاریخ بسته شدن ماه گذشته','تعداد اشخاص این هفته'):
                    _,result,_=self.ask(question=q,stream=stream)
                    self.assertNotEqual(result['meta']['status'],'done',result)
                    self.assertFalse(result['meta']['query_executed'])
        self.provider.generate.assert_not_called()
        self.assertEqual(self.calls,[])

    def test_custom_adapter_json_and_incomplete_output_are_controlled(self):
        from app.providers.base import ModelServiceError
        wire=[]
        chosen='openai/gpt-oss-120b'
        provider=OpenAIProvider(self.service._settings,model=chosen,api_key='SYNTHETIC_KEY',
            base_url='https://synthetic.invalid/v1',provider_name='custom')
        response={'model':chosen,'choices':[{'finish_reason':'stop','message':{'content':'{"intent":"DATA"}'}}]}
        def transport(request):
            wire.append(json.loads(request.content))
            return httpx.Response(200,json=response)
        with patch.object(httpx,'Client',side_effect=lambda **kw: dispatch.model_contract.REAL_CLIENT(transport=httpx.MockTransport(transport),**kw)):
            result=provider.generate('SYNTHETIC',json_mode=True)
            self.assertEqual(json.loads(result.content),{'intent':'DATA'})
            self.assertEqual(wire[-1]['response_format'],{'type':'json_object'})
            self.assertEqual(wire[-1]['model'],chosen)
            for reason,content,refusal in [('length','{"sql":',None),('stop','',None),('content_filter','{}',None),('stop','{}','refused')]:
                response['choices']=[{'finish_reason':reason,'message':{'content':content,'refusal':refusal}}]
                before=len(wire)
                with self.assertRaises(ModelServiceError):provider.generate('SYNTHETIC',json_mode=True)
                self.assertEqual(len(wire),before+1)  # No adapter retry/fallback.

    def test_cloud_schema_gate_history_and_repair_use_same_selected_profile(self):
        from app.sql_agent import agent as module
        import app.providers.factory as factory_module
        settings=self.service._settings
        profile=dict(provider='custom',model='openai/gpt-oss-120b',base_url='https://synthetic.invalid/v1',api_key='SYNTHETIC_KEY')
        provider=Mock();provider.name='custom';provider.model=profile['model']
        outputs=["SELECT COUNT(*) AS n FROM dbo.Account"]*2
        provider.generate.side_effect=lambda *a,**kw: ModelResponse(json.dumps(dict(intent='DATA',answer_type='count',answer_fields=['n'],sql=[outputs.pop(0)],clarify=None)))
        factory=SimpleNamespace(create_from_profile=Mock(return_value=provider))
        with patch.object(factory_module,'ProviderFactory',return_value=factory):
            denied=self.agent.answer('تعداد مشتریان را بشمار',snapshot=catalog.get_active_sources(),connection_profile=profile)
            self.assertEqual(denied['meta']['status'],'unsupported')
            provider.generate.assert_not_called();self.executor.execute.assert_not_called()
            self.executor.execute.side_effect=[ExecutionResult(False,[],[],False,'PRIVATE_DB_SENTINEL',1),
                                               ExecutionResult(True,['n'],[{'n':3}],False,'',1)]
            with patch.object(settings,'sql_agent_cloud_schema_approved',True):
                result=self.agent.answer('تعداد مشتریان را بشمار',snapshot=catalog.get_active_sources(),connection_profile=profile,
                    history=[{'role':'assistant','content':'PRIVATE_HISTORY_SENTINEL'}])
        self.assertEqual(result['meta']['status'],'done')
        self.assertEqual(result['meta']['model'],profile['model'])
        self.assertEqual(provider.generate.call_count,2)
        factory.create_from_profile.assert_called_once_with(profile)
        payloads=repr(provider.generate.call_args_list)
        self.assertNotIn('PRIVATE_DB_SENTINEL',payloads)
        self.assertNotIn('PRIVATE_HISTORY_SENTINEL',payloads)
        self.assertNotIn('SYNTHETIC_KEY',payloads)
        systems=[c.kwargs['system'] for c in provider.generate.call_args_list]
        self.assertEqual(systems[0],systems[1])

    def test_expired_deadline_and_cancellation_after_read_prevent_publication(self):
        from threading import Event
        from app.sql_agent.log import SqlAgentRunLog
        from app.providers.base import ModelServiceError
        log=SqlAgentRunLog('synthetic','fixture',started=-1000000)
        with self.assertRaises(ModelServiceError):self.agent._remaining(log)
        stop=Event()
        def execute(sql,params=None):
            stop.set()
            return ExecutionResult(True,['n'],[{'n':7}],False,'',1)
        self.executor.execute.side_effect=execute
        self.queries=['SELECT COUNT(*) AS n FROM dbo.Account']
        result=self.agent.answer('تعداد مشتریان را بشمار',snapshot=catalog.get_active_sources(),cancel_event=stop)
        self.assertEqual(result['meta']['status'],'cancelled')
        self.assertNotIn('table',result)
        self.assertNotEqual(result['meta']['status'],'done')

    def test_ambiguous_dimension_continuation_preserves_entity_and_filter(self):
        # The grouped projection has two columns; the old generic scalar
        # executor fake did not represent the SQL this continuation validates.
        self.executor.execute.side_effect=lambda *a,**k: ExecutionResult(True,['StateCode','n'],
            [{'StateCode':0,'n':7}],False,'',1)
        original=catalog.get_active_sources()
        sources={k:dict(v) for k,v in original.sources.items()}
        sources['lead']['crm_semantics']=dict(sources['lead']['crm_semantics'],grouping_columns={})
        snapshot=replace(original,sources=sources)
        for stream in (False,True):
            with patch.object(catalog,'get_active_sources',return_value=snapshot):
                _,first,_=self.ask(question='تعداد سرنخ‌ها به تفکیک وضعیت',stream=stream)
                self.assertEqual(first['meta']['status'],'clarify')
                self.queries=['SELECT StateCode,COUNT(*) AS n FROM dbo.LeadBase GROUP BY StateCode']
                _,second,_=self.ask(question='StateCode',stream=stream,session_id=first['session_id'])
                self.assertEqual(second['meta']['status'],'done',second)
                self.assertIn('سرنخ',self.provider.generate.call_args.args[0])
                self.assertIn('statecode',self.provider.generate.call_args.args[0])

    def test_pending_role_is_not_visible_to_another_session(self):
        _,first,_=self.ask(question='فرصت‌های باز نمونه')
        self.assertIn('semantic_pending',self.service._sessions.get_conversation_context(first['session_id']))
        for stream in (False,True):
            _,other,_=self.ask(question='مالک',stream=stream)
            self.assertNotEqual(other['session_id'],first['session_id'])
            self.assertFalse(other['meta']['query_executed'])
            self.assertIsNone((self.service._sessions.get_conversation_context(other['session_id']) or {}).get('semantic_pending'))

    def test_unknown_future_entity_works_from_snapshot_descriptors(self):
        initial=catalog.get_active_sources()
        source=dict(initial.sources['account'],physical_name='SyntheticWidget',semantic={
            'aliases_fa':['ویجت'],'name_column':'Name','label_fa':'ویجت'})
        snapshot=replace(initial,sources={'widget':source})
        for stream in (False,True):
            self.queries=['SELECT COUNT(*) AS n FROM dbo.SyntheticWidget']
            with patch.object(catalog,'get_active_sources',return_value=snapshot):
                _,result,_=self.ask(question='تعداد ویجت را بشمار',stream=stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertIn('SyntheticWidget',self.calls[-1][0])

    def test_generic_count_zero_large_and_incomplete_are_not_conflated(self):
        for stream in (False,True):
            for rows,success in [([{'n':0}],True),([{'n':2147483648}],True),([],False),([{}],False),
                                 ([{'n':None}],False),([{'n':True}],False),([{'n':-1}],False),([{'n':'7'}],False)]:
                with self.subTest(stream=stream,rows=rows):
                    self.queries=['SELECT COUNT_BIG(AccountId) AS n FROM dbo.Account']
                    self.executor.execute.side_effect=lambda sql,params=None: ExecutionResult(True,['n'],rows,False,'',1)
                    _,result,events=self.ask(question='تعداد مشتریان را بشمار',stream=stream)
                    self.assertEqual(result['meta']['status'],'done' if success else 'execution_failed')
                    if not success:
                        self.assertIsNone(result['table'])
                        self.assertEqual(self.service._sessions.get(result['session_id']),[])
                    if stream:self.assertEqual(events[-1]['status'],'done' if success else 'execution_failed')

    def test_count_of_nullable_name_and_aggregate_for_a_list_are_rejected(self):
        self.check_rejected('تعداد مشتریان را بشمار','SELECT COUNT(Name) AS n FROM dbo.Account')
        self.check_rejected('مشتریان فعال','SELECT COUNT(*) AS n FROM dbo.Account WHERE StateCode=0')

    def test_custom_profile_through_normal_and_sse_uses_real_adapter_contract(self):
        import app.providers.factory as factory_module
        profile=dict(provider='custom',model='openai/gpt-oss-120b',base_url='https://synthetic.invalid/v1',api_key='SYNTHETIC_KEY')
        provider=OpenAIProvider(self.service._settings,model=profile['model'],base_url=profile['base_url'],api_key=profile['api_key'],provider_name='custom')
        store=SimpleNamespace(get_profile=lambda *a:dict(profile),_read_state=lambda *a:{'consent_given':True})
        wire=[]
        def transport(request):
            wire.append(json.loads(request.content))
            output=json.dumps(dict(intent='DATA',answer_type='count',answer_fields=['n'],sql=['SELECT COUNT(*) AS n FROM dbo.Account'],clarify=None))
            return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':output}}]})
        factory=SimpleNamespace(create_from_profile=lambda selected:provider)
        with patch('app.services.cloud_connection.CloudConnectionStore',return_value=store), \
             patch.object(factory_module,'ProviderFactory',return_value=factory), \
             patch.object(self.service._settings,'sql_agent_cloud_schema_approved',True), \
             patch.object(httpx,'Client',side_effect=lambda **kw: dispatch.model_contract.REAL_CLIENT(transport=httpx.MockTransport(transport),**kw)):
            for stream in (False,True):
                response=self.client.post('/api/chat/stream' if stream else '/api/chat',json=dict(
                    question='تعداد مشتریان را بشمار',provider_mode='custom',model=profile['model'],connection_id='fixture-profile'))
                self.assertEqual(response.status_code,200,response.text)
                if stream:
                    events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                    result=next(e for e in events if e['type']=='meta')
                    self.assertEqual(events[-1]['status'],'done')
                else:result=response.json()
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertEqual(result['provider'],'custom')
                self.assertEqual(result['model'],profile['model'])
                self.assertEqual(result['meta']['llm_calls'],1)
                self.assertEqual(result['meta']['external_model_attempts'],1)
                self.assertEqual(result['table']['rows'],[{'n':7}])
                self.assertEqual(wire[-1]['model'],profile['model'])
                self.assertEqual(len(wire[-1]['messages']),2)
                self.assertEqual(wire[-1]['response_format'],{'type':'json_object'})

    def test_frontend_flags_cannot_authorize_cloud_schema(self):
        self.provider.name='custom'
        for stream in (False,True):
            response=self.client.post('/api/chat/stream' if stream else '/api/chat',json=dict(
                question='تعداد مشتریان را بشمار',provider_mode='local',model='ModelA:1',
                sql_agent_cloud_schema_approved=True,synthetic=True))
            self.assertEqual(response.status_code,200)
            if stream:
                events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                result=next(e for e in events if e['type']=='meta')
                self.assertEqual(events[-1]['status'],'unsupported')
            else:result=response.json()
            self.assertEqual(result['meta']['status'],'unsupported')
            self.assertEqual(result['meta']['external_model_attempts'],0)
        self.provider.generate.assert_not_called()
        self.assertEqual(self.calls,[])

    def test_unrecognized_qualifier_is_not_silently_omitted(self):
        for stream in (False,True):
            for question in ('مشتریان فعال بدون تلفن','مشتریان فعال در شهر نمونه',
                             'مشتریان که نامشان شامل عبارت نمونه است',
                             'تعداد مشتریان بدون تلفن به تفکیک StateCode'):
                _,result,_=self.ask(question=question,stream=stream)
                self.assertEqual(result['meta']['status'],'unsupported',result)
                self.assertEqual(result['meta']['reason'],'filter_unsupported')
        self.provider.generate.assert_not_called()
        self.assertEqual(self.calls,[])


if __name__ == '__main__':
    unittest.main()
