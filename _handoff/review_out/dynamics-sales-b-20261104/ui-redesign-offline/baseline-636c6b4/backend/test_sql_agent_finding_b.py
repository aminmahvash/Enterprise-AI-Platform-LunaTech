"""Finding B: temporal quotations and prepared-query admission, offline."""
import unittest
import test_sql_agent_finding_a as support
from dataclasses import replace
from datetime import date
from unittest.mock import patch
from app.services import timefilter
from app.sql_agent import catalog
from app.sql_agent.executor import CatalogIncidentSqlService


class QuotedDateFinding(support.OfflineFixture, unittest.TestCase):
    quotes = (('«','»'), ('"','"'), ("'","'"), ('‹','›'), ('“','”'))

    def utc_fixture(self):
        snapshot = catalog.get_active_sources()
        sources = {k:dict(v) for k,v in snapshot.sources.items()}
        sources['incident']['crm_semantics'] = dict(sources['incident']['crm_semantics'],timezone='UTC')
        return replace(snapshot,sources=sources)

    def test_quoted_yesterday_matches_unquoted_without_execution(self):
        baseline = None
        for left,right in (('',''), *self.quotes):
            for noun in ('تیکت‌های','تيكت هاي'):
                answers=[]
                for stream in (False,True):
                    with self.subTest(quote=left,noun=noun,stream=stream), patch.object(
                            timefilter,'tehran_today',return_value=date(2026,10,27)):
                        self.reset_spies()
                        result,answer,events=self.visible(noun+' '+left+'دیروز'+right+' را نشان بده',stream)
                        answers.append(answer)
                        self.assertEqual(result['meta'].get('reason'),'date_configuration_unverified',result)
                        self.assertEqual(result['meta']['status'],'clarify')
                        self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
                        history = self.service._sessions.get(result['session_id'])
                        self.assertEqual([item['role'] for item in history], ['user', 'assistant'])
                        self.assertEqual(history[0]['content'], noun+' '+left+'دیروز'+right+' را نشان بده')
                        self.assertEqual(history[1]['content'], answer)
                        self.assertEqual(history[1]['meta']['status'], 'clarify')
                        if stream:self.assertEqual(events[-1]['status'],'clarify')
                        if baseline is None:baseline=answer
                        self.assertEqual(answer,baseline)
                self.assertEqual(answers[0],answers[1])

    def test_explicit_quoted_names_are_not_temporal_filters(self):
        for left,right in self.quotes:
            for prefix in ('شرکت','مشتری','نام','عنوان'):
                with self.subTest(quote=left,prefix=prefix):
                    question='تعداد تیکت‌های '+prefix+' '+left+'دیروز'+right
                    self.assertFalse(timefilter.has_temporal_filter(question))
                    self.assertIsNone(timefilter.text_range(question,today=date(2026,10,27)).start)
        self.assertFalse(timefilter.has_temporal_filter('مفهوم دیروز در CRM چیست؟'))

    def test_prepared_entry_cannot_discard_original_temporal_request(self):
        from app.services.question_router import get_question_router
        question='تیکت‌های دیروز را نشان بده'
        router=get_question_router();match=router.match_prepared(question,router.classify(question,allow_data_lookup=False))
        self.reset_spies()
        result=self.service._prepared_sql_answer(match,catalog.get_active_sources(),question,'synthetic-b','synthetic-b',
            timefilter.EffectiveRange(None,None),None)
        self.assertEqual(result.meta.get('reason'),'date_configuration_unverified')
        self.assertEqual(result.meta['status'],'clarify')
        self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
        self.assertEqual(self.service._sessions.get('synthetic-b'),[])

    def test_prepared_sql_missing_or_misbound_range_is_rejected_before_executor(self):
        snapshot=self.utc_fixture()
        for replacement in (('',[]), (' WHERE [CreatedOn] >= ? AND [CreatedOn] < ?',
                    ['2026-10-25T20:30:00','2026-10-25T20:30:00'])):
            for stream in (False,True):
                with self.subTest(replacement=replacement,stream=stream), patch.object(
                        catalog,'get_active_sources',return_value=snapshot), patch.object(
                        timefilter,'tehran_today',return_value=date(2026,10,27)), patch.object(
                        CatalogIncidentSqlService,'_where_range',return_value=replacement):
                    self.reset_spies()
                    result,answer,events=self.visible('تیکت‌های دیروز را نشان بده',stream)
                    self.assertEqual(result['meta']['status'],'validation_rejected',result)
                    self.executor.execute.assert_not_called();self.provider.generate.assert_not_called()
                    self.assertEqual(result['meta']['data_reads'],0)
                    self.assertEqual(self.service._sessions.get(result['session_id']),[])
                    if stream:self.assertEqual(events[-1]['status'],'validation_rejected')

    def test_approved_fixture_keeps_parameterized_range_and_list(self):
        self.executor.execute.side_effect=self.execute_fixture
        for stream in (False,True):
            with patch.object(catalog,'get_active_sources',return_value=self.utc_fixture()), patch.object(
                    timefilter,'tehran_today',return_value=date(2026,10,27)):
                self.reset_spies()
                result,answer,events=self.visible('تیکت‌های دیروز را نشان بده',stream)
            self.assertEqual(result['meta']['status'],'done',result)
            self.assertEqual(result['meta']['answer_type'],'list')
            self.assertEqual(self.observed[-1][1],['2026-10-25T20:30:00','2026-10-26T20:30:00'])
            self.assertEqual(self.executor.execute.call_count,1)
            self.provider.generate.assert_not_called()
            self.assertEqual(self.service._sessions.get(result['session_id'])[-1]['content'],answer)


if __name__=='__main__':unittest.main()
