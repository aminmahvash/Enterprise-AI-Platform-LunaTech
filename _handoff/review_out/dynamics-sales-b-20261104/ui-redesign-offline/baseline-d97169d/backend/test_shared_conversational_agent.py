"""Installed owner runtime uses one shared LLM entry for deterministic tools."""
import test_sales_context_continuity as continuity
import test_incident_natural_catalog as natural
import json
import unittest
import sqlite3
from unittest.mock import patch
from dataclasses import replace
from datetime import datetime,timedelta,timezone


class SharedAgent(continuity.SalesContextContinuity):
    def reference_ids(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE tickets(id TEXT,state INTEGER,priority INTEGER,created TEXT)')
            db.executemany('INSERT INTO tickets VALUES(?,?,?,?)',[(r['IncidentId'],r['StateCode'],r['PriorityCode'],r['CreatedOn']) for r in self.data])
            return [r[0] for r in db.execute('SELECT id FROM tickets WHERE state=0 ORDER BY CASE priority WHEN 1 THEN 0 WHEN 2 THEN 1 WHEN 3 THEN 2 ELSE 3 END, created DESC, id DESC LIMIT 10')]

    def setUp(self):
        super().setUp()
        self.policy.conversational=True
        def response(url,headers,payload,**kwargs):
            content=payload['messages'][-1]['content']
            if content.startswith('CONVERSATION_REQUEST='):
                doc=json.loads(content.split('=',1)[1])
                request=doc['request'];kinds={t['kind'] for t in request['tokens']};context=request['context']
                explicit=[i+1 for i,k in enumerate(('first','second','third')) if k in kinds]
                reference=(explicit[0] if len(explicit)==1 else 'current' if doc['state']['has_current'] and
                    kinds&{'advice','detail','summary','current'} else None)
                text=json.dumps(dict(route='SQL',entity=context['entity'] or next(iter(request['schema']),''),
                    operation='count' if 'count' in kinds else context['operation'] or 'list',
                    status='open' if 'open' in kinds else 'preserve',priority='preserve',
                    sort='priority' if 'priority' in kinds and kinds&{'relative','sort'} else 'none',
                    reference=reference,mode='advice' if 'advice' in kinds else 'summary' if 'summary' in kinds else 'detail',
                    limit=None,relationships=[]))
            else:text='راهنمای عمومی ساختگی درباره Dynamics.'
            return dict(choices=[dict(message=dict(content=text),finish_reason='stop')],model='fixture-model')
        self.post.side_effect=response

    def test_all_required_turns_enter_model_and_keep_second(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id'];ids=self.ids(first)
            self.assertEqual(first['meta']['llm_calls'],1,first)
            for question,index in [('اولی را توضیح بده',0),('دومی را توضیح بده',1),
                    ('برای حلش چه کنم و چه جواب بدهم؟',1),('دومی را خلاصه کن',1)]:
                self.post.reset_mock();self.executor.execute.reset_mock()
                r,_=self.natural_turn(question,stream,sid)
                self.assertEqual(r['meta']['status'],'done',r)
                self.assertEqual(self.ids(r),[ids[index]])
                self.assertEqual(r['meta']['llm_calls'],1);self.post.assert_called_once()
                self.executor.execute.assert_called_once()
                wire=repr(self.post.call_args.args[2])
                for marker in natural.MARKERS:self.assertNotIn(marker,wire)
                doc=json.loads(self.post.call_args.args[2]['messages'][-1]['content'].split('=',1)[1])
                self.assertTrue(doc['state']['has_list'])
            sorted_result,_=self.natural_turn('براساس اولویت مرتب کن',stream,sid)
            self.assertEqual(sorted_result['meta']['status'],'done',sorted_result)
            self.assertEqual(self.ids(sorted_result),self.reference_ids())

    def test_many_public_turns_and_bare_pronouns_do_not_erase_current(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.natural_turn('دومی را توضیح بده',stream,sid)
            for _ in range(5):self.turn('داینامیکس را توضیح بده',stream,sid)
            for q in ('این','خلاصه‌اش','جوابش','حلش'):
                r,_=self.natural_turn(q,stream,sid)
                self.assertEqual(r['meta']['status'],'done',r)
                self.assertEqual(self.ids(r),[self.ids(first)[1]])

    def test_each_read_reaches_validator_and_rechecks_access(self):
        from app.sql_agent.validator import validate_and_bound
        for stream in (False,True):
            self.executor.execute.reset_mock()
            with patch('app.sql_agent.validator.validate_and_bound',wraps=validate_and_bound) as validator:
                r,_=self.natural_turn('تیکتهای باز',stream)
                self.assertEqual(r['meta']['status'],'done',r)
                self.assertTrue(validator.called)
                # The first list can include one bounded StringMap read.
                self.assertEqual(r['meta']['data_reads'],self.executor.execute.call_count)
                self.assertIn(r['meta']['data_reads'],(1,2))
                self.assertEqual(r['meta']['dialogue_context_status'],'committed')

    def test_general_keeps_reference_and_local_context_calls_model_without_sql(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.executor.execute.reset_mock();self.post.reset_mock()
            r,_=self.turn('داینامیکس را توضیح بده',stream,sid)
            self.assertEqual(r['meta']['llm_calls'],1);self.executor.execute.assert_not_called()
            self.post.reset_mock()
            r,_=self.turn('این نتیجه یعنی چی؟',stream,sid)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(r['meta']['llm_calls'],1);self.executor.execute.assert_not_called()
            r,_=self.natural_turn('دومی را خلاصه کن',stream,sid)
            self.assertEqual(self.ids(r),[self.ids(first)[1]])

    def test_invalid_plan_and_model_failure_never_execute_sql_or_erase_success(self):
        for stream in (False,True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            callback=self.post.side_effect
            for text in ('SYNTHETIC_BAD_JSON','{"tool":"read","use_context":true,"sql":"DELETE"}'):
                self.post.side_effect=None
                self.post.return_value=dict(choices=[dict(message=dict(content=text),finish_reason='stop')])
                self.executor.execute.reset_mock()
                r,_=self.turn('دومی را توضیح بده',stream,sid)
                self.assertNotEqual(r['meta']['status'],'done',r);self.executor.execute.assert_not_called()
            self.post.side_effect=callback
            r,_=self.natural_turn('دومی را خلاصه کن',stream,sid)
            self.assertEqual(self.ids(r),[self.ids(first)[1]])

    def test_newer_turn_during_agent_plan_prevents_sql(self):
        first,_=self.natural_turn('تیکتهای باز');sid=first['session_id'];callback=self.post.side_effect
        def newer(*a,**k):
            self.service.session_store.begin_turn(sid)
            return callback(*a,**k)
        self.post.side_effect=newer;self.executor.execute.reset_mock()
        r,_=self.turn('دومی را توضیح بده',session=sid)
        self.assertNotEqual(r['meta']['status'],'done',r);self.executor.execute.assert_not_called()
        self.assertEqual(r['meta']['dialogue_context_status'],'rejected_stale')

    def test_expired_access_and_write_requests_never_call_model_or_sql(self):
        for q in ('تیکت ساختگی را حذف کن','دسترسی کاربر را زیاد کن'):
            self.post.reset_mock();self.executor.execute.reset_mock()
            r,_=self.turn(q)
            self.assertNotEqual(r['meta']['status'],'done',r);self.post.assert_not_called();self.executor.execute.assert_not_called()
        self.principal=replace(self.principal,sql_grant=replace(self.principal.sql_grant,expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
        self.post.reset_mock();self.executor.execute.reset_mock()
        r,_=self.turn('تیکتهای باز')
        self.assertNotEqual(r['meta']['status'],'done',r);self.post.assert_not_called();self.executor.execute.assert_not_called()


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(SharedAgent(name) for name in SharedAgent.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
