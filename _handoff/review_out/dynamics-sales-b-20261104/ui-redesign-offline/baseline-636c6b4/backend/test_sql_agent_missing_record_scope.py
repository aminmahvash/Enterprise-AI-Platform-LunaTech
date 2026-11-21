"""Bare singular ticket fields require a trusted record before any SQL."""
import unittest
import test_sql_agent_finding_a as support
from app.services.question_router import reference_question_kind


class MissingRecordScope(support.OfflineFixture, unittest.TestCase):
    def test_missing_ticket_reference_clarifies_before_generation_or_execution(self):
        for question in ('وضعیت تیکت را بگو','وضعیت تیکت','مالک تیکت را بگو','مسئول تیکت را نشان بده'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):
                    self.reset_spies(['SELECT TOP 1 IncidentId,StateCode FROM dbo.Incident ORDER BY IncidentId'])
                    result,answer,events=self.visible(question,stream)
                    self.assertEqual(result['meta']['status'],'clarify',result)
                    self.assertFalse(result['meta']['query_executed'])
                    self.provider.generate.assert_not_called();self.executor.execute.assert_not_called()
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual([item['role'] for item in history], ['user', 'assistant'])
                    self.assertEqual(history[0]['content'], question)
                    self.assertEqual(history[1]['content'], answer)
                    self.assertEqual(history[1]['meta']['status'], 'clarify')
                    if events:self.assertEqual(events[-1]['status'],'clarify')

    def test_plural_explicit_record_and_distribution_requests_are_not_bare_references(self):
        for question in ('وضعیت تیکت‌های بسته را نشان بده','وضعیت تیکت TKT-0001 چیست؟',
                         'تعداد تیکت‌ها به تفکیک StateCode'):
            with self.subTest(question=question):
                self.assertIsNone(reference_question_kind(question))

    def test_closed_latest_record_question_does_not_treat_grammar_as_customer_name(self):
        self.executor.execute.side_effect=self.execute_fixture
        for question in ('آخرین تیکت ثبت شده کدام است؟','آخرین تیکت ثبت‌شده چیست؟'):
            for stream in (False,True):
                with self.subTest(question=question,stream=stream):
                    self.reset_spies()
                    result,answer,events=self.visible(question,stream)
                    self.assertEqual(result['meta']['status'],'done',result)
                    self.assertEqual(result['meta']['template_id'],'INCIDENT_LATEST_SQL')
                    self.assertEqual(len(result['table']['rows']),1)
                    self.assertEqual(self.executor.execute.call_count,1)
                    self.provider.generate.assert_not_called()
                    if events:self.assertEqual(events[-1]['status'],'done')

    def test_successful_generated_answer_keeps_final_status_in_history(self):
        for stream in (False,True):
            with self.subTest(stream=stream):
                self.reset_spies(['SELECT COUNT_BIG(ContactId) AS n FROM dbo.Contact'])
                result,answer,events=self.visible('تعداد اشخاص را بشمار',stream)
                self.assertEqual(result['meta']['status'],'done')
                last=self.service._sessions.get(result['session_id'])[-1]
                self.assertEqual(last['content'],answer)
                self.assertEqual(last.get('meta',{}).get('status'),'done')


if __name__=='__main__':unittest.main()
