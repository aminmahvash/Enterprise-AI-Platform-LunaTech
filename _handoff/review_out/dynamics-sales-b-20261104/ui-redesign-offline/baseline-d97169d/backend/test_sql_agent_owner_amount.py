"""D3 exact registered amount, synthetic SQL/HTTP boundaries, no providers."""
import unittest
from decimal import Decimal
from dataclasses import replace
from unittest.mock import patch, Mock
from uuid import UUID
import test_sql_agent_finding_a as support
from app.sql_agent.executor import ExecutionResult
from app.sql_agent import catalog
from app.sql.client import SqlAgentReadOnlyClient

RECORD=str(UUID(int=440))


class OwnerAmount(support.OfflineFixture, unittest.TestCase):
    def question(self, field='برآوردی'):
        return 'مبلغ '+field+' فرصت با شناسه '+RECORD+' را نشان بده'

    def test_explicit_decimal_zero_and_null_in_normal_sse_and_history(self):
        for value,rendered in (('9007199254740993.1234','9007199254740993.1234'),('0.0000','0.0000'),(None,'ثبت نشده')):
            for stream in (False,True):
                with self.subTest(value=value,stream=stream):
                    self.reset_spies()
                    self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,
                        ['OpportunityId','EstimatedValue'],[{'OpportunityId':RECORD,'EstimatedValue':value}],False,'',1)
                    r,a,e=self.visible(self.question(),stream)
                    self.assertEqual(r['meta']['status'],'done',r)
                    self.assertIn(rendered,a)
                    self.assertEqual(r['table']['rows'][0]['EstimatedValue'],value)
                    self.assertEqual(self.executor.execute.call_count,1)
                    self.assertEqual(self.executor.execute.call_args.args[1],[RECORD])
                    self.assertNotIn(RECORD,self.executor.execute.call_args.args[0])
                    self.provider.generate.assert_not_called()
                    history=self.service._sessions.get(r['session_id'])
                    self.assertEqual([m['role'] for m in history],['user','assistant'])
                    self.assertEqual(history[-1]['content'],a)
                    self.assertEqual(history[-1]['meta']['status'],'done')
                    self.assertNotIn('ریال',a);self.assertNotIn('تومان',a)
                    if e:self.assertEqual(e[-1]['status'],'done')

    def test_ambiguous_actual_unavailable_and_unknown_reference_never_read(self):
        for q,reason in ((self.question(''),'amount_field_ambiguous'),
                         (self.question('واقعی'),'amount_column_unavailable'),
                         ('مبلغ برآوردی این فرصت چیست؟','amount_reference_missing'),
                         (self.question()+' با اولویت بالا','amount_scope_unsupported')):
            for stream in (False,True):
                self.reset_spies();r,a,e=self.visible(q,stream)
                self.assertIn(r['meta']['status'],('clarify','unsupported'))
                self.assertEqual(r['meta']['reason'],reason)
                self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()

    def test_amount_currency_is_shown_only_from_approved_source_contract(self):
        snapshot=catalog.get_active_sources();sources={k:dict(v) for k,v in snapshot.sources.items()}
        sources['opportunity']['semantic']=dict(sources['opportunity']['semantic'],
            amount_columns={'EstimatedValue':{'currency_basis':'approved_single_currency','currency_label':'واحد نمونه'}})
        self.reset_spies()
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['OpportunityId','EstimatedValue'],
            [{'OpportunityId':RECORD,'EstimatedValue':'12.3400'}],False,'',1)
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,sources=sources)):
            r,a,e=self.visible(self.question(),False)
        self.assertEqual(r['meta']['status'],'done',r)
        self.assertIn('12.3400 واحد نمونه',a)
        self.provider.generate.assert_not_called()

    def test_actual_field_in_explicit_offline_allowlist_is_not_replaced_by_estimate(self):
        snapshot=catalog.get_active_sources();sources={k:dict(v) for k,v in snapshot.sources.items()}
        sources['opportunity']['columns']=tuple(sources['opportunity']['columns'])+('ActualValue',)
        sources['opportunity']['semantic']=dict(sources['opportunity']['semantic'],amount_columns={
            **sources['opportunity']['semantic']['amount_columns'],'ActualValue':{'currency_basis':'unconfirmed'}})
        self.reset_spies()
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['OpportunityId','ActualValue'],
            [{'OpportunityId':RECORD,'ActualValue':'12.3400'}],False,'',1)
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,sources=sources)):
            r,a,e=self.visible(self.question('واقعی'),False)
        self.assertEqual(r['meta']['status'],'done',r)
        self.assertEqual(r['table']['rows'][0]['ActualValue'],'12.3400')
        self.assertNotIn('EstimatedValue',self.executor.execute.call_args.args[0])
        self.provider.generate.assert_not_called()

    def test_allowlisted_but_undeclared_amount_field_still_stops(self):
        snapshot=catalog.get_active_sources();sources={k:dict(v) for k,v in snapshot.sources.items()}
        sources['opportunity']['columns']=tuple(sources['opportunity']['columns'])+('ActualValue',)
        self.reset_spies()
        with patch.object(catalog,'get_active_sources',return_value=replace(snapshot,sources=sources)):
            r,a,e=self.visible(self.question('واقعی'),False)
        self.assertEqual(r['meta']['status'],'unsupported',r)
        self.assertEqual(r['meta']['reason'],'amount_column_unavailable')
        self.executor.execute.assert_not_called();self.provider.generate.assert_not_called()

    def test_execution_failure_empty_result_and_float_are_not_conflated(self):
        cases=((ExecutionResult(False,[],[],False,'synthetic failure',1),'execution_failed'),
               (ExecutionResult(True,['OpportunityId','EstimatedValue'],[],False,'',1),'done'),
               (ExecutionResult(True,['OpportunityId','EstimatedValue'],[{'OpportunityId':RECORD,'EstimatedValue':1.1}],False,'',1),'execution_failed'))
        for payload,status in cases:
            for stream in (False,True):
                self.reset_spies();self.executor.execute.side_effect=lambda *a,**k:payload
                r,a,e=self.visible(self.question(),stream)
                self.assertEqual(r['meta']['status'],status,r)
                self.assertEqual(self.executor.execute.call_count,1)
                self.provider.generate.assert_not_called()
                history=self.service._sessions.get(r['session_id'])
                self.assertEqual([m['role'] for m in history],['user','assistant'])
                self.assertEqual(history[-1]['meta']['status'],status)
                if e:self.assertEqual(e[-1]['status'],status)

    def test_storage_failure_is_not_success_and_does_not_seed_a_record_reference(self):
        self.reset_spies()
        self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['OpportunityId','EstimatedValue'],
            [{'OpportunityId':RECORD,'EstimatedValue':'12.3400'}],False,'',1)
        with patch.object(self.service._sessions,'append_exchange',side_effect=RuntimeError('synthetic failure')):
            r,a,e=self.visible(self.question(),False)
        self.assertEqual(r['meta']['status'],'pipeline_failed')
        self.assertEqual(r['meta']['code'],'HISTORY_WRITE_FAILED')
        self.assertEqual(self.service._sessions.get(r['session_id']),[])
        self.assertFalse((self.service._sessions.get_conversation_context(r['session_id']) or {}).get('last_record'))

    def test_concurrent_amount_requests_keep_bound_ids_and_results_separate(self):
        from concurrent.futures import ThreadPoolExecutor
        other=str(UUID(int=441));values={RECORD:'1.0001',other:'2.0002'}
        self.reset_spies()
        self.executor.execute.side_effect=lambda sql,params:ExecutionResult(True,['OpportunityId','EstimatedValue'],
            [{'OpportunityId':params[0],'EstimatedValue':values[params[0]]}],False,'',1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda key:self.visible(self.question().replace(RECORD,key),False),(RECORD,other)))
        self.assertNotEqual(results[0][0]['session_id'],results[1][0]['session_id'])
        for key,(r,a,e) in zip((RECORD,other),results):
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['table']['rows'][0]['EstimatedValue'],values[key])
            self.assertEqual(self.service._sessions.get(r['session_id'])[-1]['content'],a)
        self.assertEqual(self.executor.execute.call_count,2)
        self.provider.generate.assert_not_called()

    def test_readonly_driver_preserves_decimal_before_json_encoding(self):
        raw=Decimal('9007199254740993.1234')
        cursor=Mock();cursor.description=[('amount',)];cursor.fetchmany.side_effect=[[(raw,)],[]]
        connection=Mock();connection.cursor.return_value=cursor
        client=SqlAgentReadOnlyClient(self.service._settings,driver='synthetic-driver')
        with patch.object(client,'_connect',return_value=connection):
            result=client.exec_readonly('SELECT EstimatedValue AS amount FROM dbo.OpportunityBase',max_rows=2,timeout=3)
        self.assertEqual(result['rows'][0]['amount'],str(raw))
        connection.close.assert_called_once()


if __name__=='__main__':unittest.main()
