"""Small reproductions of owner-runtime failures observed over real HTTP."""
import test_shared_conversational_agent as shared
import unittest
from app.providers.base import ModelServiceError
from app.sql_agent.executor import ExecutionResult
from unittest.mock import patch


class LiveRepairs(shared.SharedAgent):
    def test_actual_adapter_requests_a_closed_semantic_response_schema(self):
        original=self.post.side_effect
        def strict(url,headers,payload,**kw):
            if payload['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):
                response=payload.get('response_format') or {}
                self.assertEqual(response.get('type'),'json_schema')
                contract=response['json_schema'];self.assertIs(contract['strict'],True)
                schema=contract['schema'];self.assertIs(schema['additionalProperties'],False)
                self.assertEqual(set(schema['required']),set(schema['properties']))
                self.assertNotIn('sql',schema['properties'])
                if 'anyOf' in schema['properties']['reference']:
                    raise ModelServiceError('OPENAI_REQUEST_FAILED','Synthetic vendor nullable-reference rejection',400)
            return original(url,headers,payload,**kw)
        self.post.side_effect=strict
        result,_=self.natural_turn('تیکتهای باز')
        self.assertEqual(result['meta']['status'],'done',result['meta'])
        detail,_=self.natural_turn('اولی را توضیح بده',sid=result['session_id'])
        self.assertEqual(detail['meta']['status'],'done',detail['meta'])
    def test_json_mode_provider_requirement_is_met_before_internal_read(self):
        original=self.post.side_effect
        def constrained(url,headers,payload,**kw):
            if ((payload.get('response_format') or {}).get('type')=='json_object' and
                    'json' not in ' '.join(m['content'] for m in payload['messages']).lower()):
                raise ModelServiceError('OPENAI_REQUEST_FAILED','Synthetic protocol rejection',400)
            return original(url,headers,payload,**kw)
        self.post.side_effect=constrained
        for stream in (False,True):
            result,_=self.natural_turn('تیکت‌های باز را لیست کن',stream)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            self.assertTrue(self.ids(result))

    def test_colloquial_advice_rereads_current_and_labels_policy_b(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.natural_turn('دومی را توضیح بده',stream,sid)
            result,_=self.natural_turn('برای حلش باید چیکار کنم و چی جوابشو بدم؟',stream,sid)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            self.assertIsNotNone(result.get('table'),result['meta'])
            self.assertEqual(self.ids(result),[self.ids(first)[1]],result['meta'])
            self.assertIn('اطلاعات ثبت‌شده',result['answer'])
            self.assertIn('راهنمای عمومی، نه تحلیل اختصاصی این تیکت',result['answer'])

    def test_repeat_and_sort_followups_use_the_existing_list_scope(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            second,_=self.natural_turn('دومی را دوباره نشان بده',stream,sid)
            self.assertEqual(second['meta']['status'],'done',second['meta'])
            self.assertEqual(self.ids(second),[self.ids(first)[1]],second['meta'])
            ordered,_=self.natural_turn('همان فهرست را بر اساس اولویت مرتب کن',stream,sid)
            self.assertEqual(ordered['meta']['status'],'done',ordered['meta'])
            self.assertEqual(self.ids(ordered),self.reference_ids(),ordered['meta'])
            current,_=self.natural_turn('اولی را توضیح بده',stream,sid)
            self.assertEqual(self.ids(current),[self.reference_ids()[0]],current['meta'])

    def test_unproven_answer_actor_never_falls_into_customer_count(self):
        questions=('تعداد تیکت‌هایی که آقای PERSON_SENTINEL از شرکت COMPANY_SENTINEL را جواب داده چند تاست؟',
            'چند تیکت شرکت COMPANY_SENTINEL را آقای PERSON_SENTINEL پاسخ داده؟',
            'تعداد تیکتای جواب داده شده توسط آقای PERSON_SENTINEL برای شرکت COMPANY_SENTINEL چقدره؟')
        def rows(sql,*a,**k):return ExecutionResult(True,[],[],False,'',1)
        for q in questions:
            for stream in (False,True):
                self.executor.execute.reset_mock();self.executor.execute.side_effect=rows
                result,_=self.turn(q,stream)
                self.assertIn(result['meta'].get('reason'),('response_relationship_unverified','relationship_unsupported'),result['meta'])
                self.assertNotEqual(result['meta']['status'],'done')
                self.executor.execute.assert_not_called()
                for call in self.post.call_args_list:
                    self.assertNotIn('PERSON_SENTINEL',repr(call.args[2]))
                    self.assertNotIn('COMPANY_SENTINEL',repr(call.args[2]))

    def test_relative_priority_typo_variants_preserve_filter_and_count(self):
        for q in ('نسبت به اولیت برایم لیست کن','همان تیکت‌ها را به ترتیب اولویت بچین','همونا رو با اولویت مرتب کن'):
            for stream in (False,True):
                first,_=self.natural_turn('تیکتهای باز',stream)
                result,_=self.natural_turn(q,stream,first['session_id'])
                self.assertEqual(result['meta']['status'],'done',result['meta'])
                self.assertEqual(self.ids(result),self.reference_ids())
                self.assertEqual(result['meta']['llm_calls'],1)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(LiveRepairs(name) for name in LiveRepairs.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
