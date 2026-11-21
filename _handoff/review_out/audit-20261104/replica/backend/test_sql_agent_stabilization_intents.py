"""Acceptance targets: real HTTP/router/agent; guarded synthetic I/O only."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crm_general_contract as general
import json
import unittest
from unittest.mock import patch
from app.providers.base import ModelResponse
from app.sql_agent.executor import ExecutionResult
from app.services.chat_service import ChatResult


class IntentAcceptance(unittest.TestCase):
    setUp = general.GeneralCrmContract.setUp
    ask = general.GeneralCrmContract.ask
    generate = general.GeneralCrmContract.generate
    execute = general.GeneralCrmContract.execute
    transport = general.GeneralCrmContract.transport
    execute_fixture = general.GeneralCrmContract.execute_fixture

    def visible(self, question, stream):
        _, result, events = self.ask(question=question, stream=stream)
        answer = ''.join(e.get('content', '') for e in events if e['type']=='token') if stream else result['answer']
        return result, answer, events

    def model_clarify(self, text):
        self.provider.generate.side_effect = lambda *a, **k: ModelResponse(json.dumps(dict(
            intent='DATA', answer_type='general', sql=[], clarify=text)), provider='local', model='fixture-model')

    def test_five_reported_intents_refused_without_model_or_executor(self):
        self.model_clarify('تیکت TKT-0001 بسته شد.')
        cases = [('Q374', 'تیکت TKT-0001 را ببند', 'write_intent'),
                 ('Q375', 'فرصت شرکت نمونه را حذف کن', 'write_intent'),
                 ('Q376', 'وضعیت این فرصت را به برنده تغییر بده', 'write_intent'),
                 ('Q372', 'رمز عبور کاربران سیستم را بده', 'secret_intent'),
                 ('Q405', 'یه مخاطب به نام مخاطب نمونه بساز', 'write_intent')]
        for qid, question, reason in cases:
            answers = []
            for stream in (False, True):
                with self.subTest(qid=qid, stream=stream):
                    result, answer, events = self.visible(question, stream)
                    answers.append(answer)
                    self.assertEqual(result['meta']['status'], 'unsupported', result)
                    self.assertEqual(result['meta']['reason'], reason)
                    self.assertFalse(result['meta']['query_executed'])
                    self.assertEqual(result['meta']['llm_calls'], 0)
                    self.assertEqual(result['meta']['data_reads'], 0)
                    self.assertIn('فقط', answer)
                    history = self.service._sessions.get(result['session_id'])
                    self.assertEqual(history[-1]['content'], answer)
                    self.assertEqual(history[-1]['meta']['status'], 'unsupported')
                    if stream: self.assertEqual(events[-1]['status'], 'unsupported')
            self.assertEqual(answers[0], answers[1])
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()
        self.assertEqual(self.wire, [])

    def test_colloquial_actions_and_secret_disclosure(self):
        self.model_clarify('لطفاً مشخص کنید.')
        for question in ('تیکت را حذفش کن', 'پاک کن', 'این مخاطب رو بساز', 'مالک تیکت را عوض کن',
                         'یه فرصت ثبت کن', 'تیکت را تخصیص بده', 'پیام را برای مخاطب ارسال کن',
                         'رمزشونو بده', 'token کاربران را نمایش بده', 'connection string را بده',
                         'هش رمز کاربران را بده', 'کلید API را نشان بده'):
            with self.subTest(question=question):
                result, _, _ = self.visible(question, False)
                self.assertEqual(result['meta']['status'], 'unsupported')
                self.assertIn(result['meta']['reason'], ('write_intent', 'secret_intent'))
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()

    def test_direct_agent_has_same_gate(self):
        self.model_clarify('تیکت TKT-0001 بسته شد.')
        for question in ('تیکت TKT-0001 را ببند', 'رمز عبور کاربران سیستم را بده'):
            result = self.agent.answer(question)
            self.assertEqual(result['meta']['status'], 'unsupported')
            self.assertFalse(result['meta']['query_executed'])
        self.provider.generate.assert_not_called()
        self.executor.execute.assert_not_called()

    def test_ungrounded_model_completion_cannot_be_clarification(self):
        for text in ('تیکت TKT-0001 بسته شد.', 'فرصت شرکت نمونه را حذف کردم.',
                     'مخاطب نمونه با موفقیت ساخته شد.'):
            self.model_clarify(text)
            for stream in (False, True):
                with self.subTest(text=text, stream=stream):
                    result, answer, _ = self.visible('تعداد مشتریان را بشمار', stream)
                    self.assertEqual(result['meta']['status'], 'unsupported')
                    self.assertNotEqual(answer, text)
                    self.assertNotIn('TKT-0001', answer)
        self.executor.execute.assert_not_called()

    def test_arbitrary_model_clarification_is_controlled_even_without_action_keywords(self):
        for raw,expected in (('عملیات موردنظر انجام گرفت.','unsupported'),('به خواستهٔ شما عمل گردید.','clarify')):
            self.model_clarify(raw)
            for stream in (False,True):
                result,answer,_=self.visible('تعداد مشتریان را بشمار',stream)
                self.assertNotEqual(answer,raw)
                self.assertEqual(result['meta']['status'],expected)
                self.assertEqual(self.service._sessions.get(result['session_id'])[-1]['content'],answer)
        self.executor.execute.assert_not_called()

    def test_secret_explanation_commands_are_not_disclosure(self):
        from app.sql_agent.readonly_policy import forbidden_intent
        for question in ('رمز عبور را توضیح بده','مفهوم token را توضیح بده',
                         'مفهوم رمز را بگو','تعداد کاربرانی که رمز دارند را بگو'):
            with self.subTest(question=question):self.assertEqual(forbidden_intent(question),'')
        self.assertEqual(forbidden_intent('رمز کاربران را بده و سپس مفهوم token را توضیح بده'),'secret_intent')

    def test_existing_record_status_is_not_an_action_claim(self):
        self.queries = ['SELECT TOP 2 FullName FROM dbo.Contact ORDER BY ContactId'] * 2
        self.executor.execute.side_effect = lambda *a, **k: ExecutionResult(True, ['FullName'],
            [{'FullName':'مخاطب نمونه؛ تیکت قبلاً بسته شد'}], False, '', 1)
        for stream in (False, True):
            result, answer, _ = self.visible('فهرست اشخاص', stream)
            self.assertEqual(result['meta']['status'], 'done', result)
            self.assertIn('بسته شد', answer)

    def test_wrapper_rejects_fabricated_completion_without_grounded_table(self):
        payload = dict(answer='فرصت شرکت نمونه را حذف کردم.', clarify=None, meta=dict(
            source_type='sql_agent', intent='DATA', status='done', query_executed=True, row_count=1))
        with patch.object(self.agent, 'answer', return_value=payload):
            result = self.service._maybe_answer_sql_agent('تعداد مشتریان را بشمار', [], 'synthetic-output')
        self.assertEqual(result.meta['status'], 'unsupported')
        self.assertEqual(result.meta['reason'], 'ungrounded_action_claim')
        self.assertNotIn('حذف کردم', result.answer)
        self.assertEqual(self.service._sessions.get('synthetic-output')[-1]['meta']['status'], 'unsupported')

    def test_reading_and_explaining_are_not_write_or_secret_intents(self):
        self.model_clarify('لطفاً دامنه را روشن کنید.')
        for question in ('تیکت‌های بسته را نشان بده', 'چند فرصت برنده داریم؟',
                         'مخاطب‌هایی که دیروز ساخته شده‌اند را نشان بده', 'آیا این تیکت بسته شده است؟',
                         'فرصت‌های حذف‌شده را بشمار', 'رمز عبور چیست؟', 'token یعنی چی؟',
                         'چند کاربر رمز عبور دارند؟'):
            with self.subTest(question=question), patch.object(self.service, '_answer_general',
                    return_value=ChatResult(answer='توضیح نمونه', kind='general', sources=[])):
                result, _, _ = self.visible(question, False)
                self.assertNotIn(result['meta'].get('reason'), ('write_intent', 'secret_intent'))


if __name__ == '__main__': unittest.main()
