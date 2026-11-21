"""Q357 plus date contract loss in prepared/model/repair; fixed clocks only."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sql_agent_stabilization_intents as fixture
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from app.sql_agent import catalog
from app.sql_agent.semantic_request import norm, parse_request
from app.sql_agent.executor import ExecutionResult
from app.services import timefilter
from app.services.question_router import _norm as route_norm
from app.sql_agent.validator import SqlValidationError


class DateAcceptance(unittest.TestCase):
    setUp = fixture.IntentAcceptance.setUp
    ask = fixture.IntentAcceptance.ask
    visible = fixture.IntentAcceptance.visible
    generate = fixture.IntentAcceptance.generate
    execute = fixture.IntentAcceptance.execute
    transport = fixture.IntentAcceptance.transport
    execute_fixture = fixture.IntentAcceptance.execute_fixture

    def utc_fixture(self):
        snapshot = catalog.get_active_sources()
        sources = {k:dict(v) for k,v in snapshot.sources.items()}
        sources['incident']['crm_semantics'] = dict(sources['incident']['crm_semantics'],timezone='UTC')
        return replace(snapshot, sources=sources)

    def test_Q357_spellings_both_stop_on_unapproved_storage_without_count_fallback(self):
        for question in ('تیکت‌های دیروز','تيكت هاي ديروز'):
            for stream in (False, True):
                with self.subTest(question=question, stream=stream), patch.object(timefilter,'tehran_today',return_value=date(2026,10,27)):
                    result, _, _ = self.visible(question,stream)
                    self.assertEqual(result['meta'].get('reason'),'date_configuration_unverified',result)
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertEqual(result['meta']['llm_calls'],0)
                    self.assertEqual(result['meta']['data_reads'],0)
        self.provider.generate.assert_not_called(); self.executor.execute.assert_not_called()

    def test_approved_fixture_Q357_is_a_list_with_half_open_Tehran_UTC_bounds(self):
        self.executor.execute.side_effect=self.execute_fixture
        self.incident_times={0:'2026-10-25T20:29:59',1:'2026-10-25T20:30:00',
                             2:'2026-10-26T20:30:00',3:'2026-10-26T20:29:59'}
        snapshot=self.utc_fixture()
        for question in ('تیکت‌های دیروز','تيكت هاي ديروز'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream), patch.object(catalog,'get_active_sources',return_value=snapshot), \
                     patch.object(timefilter,'tehran_today',return_value=date(2026,10,27)):
                    result, _, _=self.visible(question,stream)
                self.assertEqual(result['meta']['status'],'done',result)
                self.assertEqual(result['meta']['answer_type'],'list')
                self.assertEqual(len(result['table']['rows']),2)
                sql, params=self.observed[-1]
                self.assertEqual(params,['2026-10-25T20:30:00','2026-10-26T20:30:00'])
                self.assertIn('>= ?',sql);self.assertIn('< ?',sql)
        self.provider.generate.assert_not_called()

    def test_recognized_but_unresolved_time_never_executes_or_uses_ui_fallback(self):
        self.queries=['SELECT TOP 2 Title FROM dbo.Incident ORDER BY IncidentId']*8
        for question in ('تیکت‌های هفته پیش','تيكت هاي ديروز'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream), patch.object(timefilter,'tehran_today',return_value=date(2026,10,27)):
                    result, _, _=self.visible(question,stream)
                    self.assertFalse(result['meta']['query_executed'],result)
        self.executor.execute.assert_not_called()
        value=timefilter.resolve_effective_range('تیکت‌های هفته پیش','30d',today=date(2026,10,27))
        self.assertTrue(value.needs_clarification)

    def test_time_words_inside_names_are_not_record_date_filters(self):
        for question in ('شرکت دیروز چند تیکت دارد؟','تعداد مشتریان با نام «شرکت دیروز»',
                         'مفهوم دیروز در CRM چیست؟'):
            with self.subTest(question=question):
                value=timefilter.text_range(question,today=date(2026,10,27))
                self.assertIsNone(value.start)

    def test_normalization_and_original_name_value(self):
        original='مخاطب نمونه كيان ١'
        question='تعداد مخاطبان با نام «'+original+'»'
        request=parse_request(question,catalog.get_active_sources())
        self.assertFalse(request.issue,request)
        self.assertEqual(request.predicates[0].values,(original,))
        for text in ('تيكت هاي ديروز','تیکت\u200cهای دیروز','تيكت هاى ديروز ١۲'):
            self.assertEqual(norm(text),route_norm(text))
            self.assertEqual(norm(text),timefilter._norm(text))

    def test_model_and_repair_cannot_weaken_the_resolved_date_predicate(self):
        start,end='2026-10-25T20:30:00','2026-10-26T20:30:00'
        good=f"SELECT TOP 2 Title FROM dbo.Incident WHERE CreatedOn >= '{start}' AND CreatedOn < '{end}' ORDER BY IncidentId"
        bad_queries=(good.replace(' AND CreatedOn', ' OR CreatedOn'),
            good.replace(f"CreatedOn >= '{start}'",'1=1'), good.replace('CreatedOn <','CreatedOn <='),
            good.replace('WHERE','WHERE 1=1 OR'), good.replace(f"'{end}'",f"'{start}'"))
        for repair in (False,True):
            for bad in bad_queries:
                with self.subTest(repair=repair,bad=bad):
                    self.queries=[good,bad] if repair else [bad]
                    self.executor.execute.reset_mock();self.provider.generate.reset_mock()
                    self.executor.execute.side_effect=lambda *a,**k: ExecutionResult(False,[],[],False,'synthetic failure',1)
                    with patch.object(self.agent,'_call_generate',wraps=self.agent._call_generate) as gen, \
                         patch.object(self.agent,'_call_repair',wraps=self.agent._call_repair) as fix:
                        result=self.agent.answer('تیکت‌های دیروز را نشان بده',snapshot=self.utc_fixture(),start_date=start,end_date=end)
                    self.assertEqual(result['meta']['status'],'validation_rejected',result)
                    self.assertEqual(self.executor.execute.call_count,int(repair))
                    self.assertEqual(self.provider.generate.call_count,2 if repair else 1)
                    if repair:
                        self.assertIs(gen.call_args.kwargs['semantic_request'],fix.call_args.kwargs['semantic_request'])
                        self.assertEqual(fix.call_args.kwargs['semantic_request'].start_date,start)

    def test_direct_date_request_without_resolved_range_stops_before_model(self):
        self.queries=['SELECT TOP 2 Title FROM dbo.Incident ORDER BY IncidentId']
        result=self.agent.answer('تیکت‌های امروز را نشان بده',snapshot=self.utc_fixture())
        self.assertIn(result['meta']['status'],('clarify','unsupported'))
        self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()

    def test_fixed_utc_instants_around_Tehran_midnight(self):
        for stamp, expected in (('2026-10-26T20:29:59+00:00',date(2026,10,26)),
                                ('2026-10-26T20:30:00+00:00',date(2026,10,27))):
            with self.subTest(stamp=stamp), patch.object(timefilter,'datetime') as clock:
                clock.now.return_value=datetime.fromisoformat(stamp).astimezone(timefilter.TEHRAN)
                self.assertEqual(timefilter.tehran_today(),expected)
        self.assertEqual(timefilter.text_range('تيكت هاي امروز',today=date(2026,10,27)).start,date(2026,10,27))
        self.assertIsNotNone(timefilter.text_range('تیکت‌های این ماه',today=date(2026,10,27)).start)

    def test_two_simultaneous_date_contracts_do_not_share_state(self):
        import json
        from threading import Barrier
        from app.providers.base import ModelResponse
        barrier=Barrier(2)
        def generate(question,**kwargs):
            contract=json.loads(kwargs['system'].split('REQUEST_CONTRACT=')[1].splitlines()[0])
            barrier.wait(5)
            sql=f"SELECT TOP 2 Title FROM dbo.Incident WHERE CreatedOn >= '{contract['start_date']}' AND CreatedOn < '{contract['end_date']}' ORDER BY IncidentId"
            return ModelResponse(json.dumps(dict(intent='DATA',answer_type='list',sql=[sql],clarify=None)),provider='local',model='fixture-model')
        self.provider.generate.side_effect=generate
        snapshot=self.utc_fixture()
        ranges=[('2026-10-25T20:30:00','2026-10-26T20:30:00'),('2026-10-24T20:30:00','2026-10-25T20:30:00')]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(self.agent.answer,'تیکت‌های دیروز را نشان بده',session_id=str(i),
                snapshot=snapshot,start_date=start,end_date=end) for i,(start,end) in enumerate(ranges)]
            results=[f.result(10) for f in futures]
        self.assertEqual([r['meta']['status'] for r in results],['done','done'])
        for result,(start,end) in zip(results,ranges):
            self.assertIn(start,result['meta']['generated_sql']);self.assertIn(end,result['meta']['generated_sql'])
        self.assertEqual({tuple(params) for _,params in self.calls},set(ranges))


if __name__=='__main__':unittest.main()
