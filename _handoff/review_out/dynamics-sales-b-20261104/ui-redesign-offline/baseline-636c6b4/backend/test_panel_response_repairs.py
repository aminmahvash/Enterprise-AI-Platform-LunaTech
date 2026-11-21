"""Reported panel failures through real owner normal/SSE ASGI endpoints."""
import json,unittest
from pathlib import Path
from unittest.mock import patch
import test_stage2_owner_tools as fixture

OWNER='نازنین نمونگی'
class Panel(fixture.OwnerTools):
    def setUp(self):
        super().setUp()
        self.service._owner_snapshot_loader=lambda:self.snapshot
        self.service._settings.sql_agent_log_path=str(Path(self.folder.name)/'metrics.jsonl')
        self.db.execute('UPDATE dbo.Account SET StateCode=0 WHERE AccountId=?',(fixture.CUSTOMER,))
        self.db.execute('UPDATE dbo.Account SET StateCode=1 WHERE AccountId=?',(fixture.OTHER,))
        self.db.execute('UPDATE dbo.Incident SET OwnerId=?,OwnerIdName=? WHERE IncidentId IN (?,?)',
            (self.id(501),OWNER,self.id(1),self.id(2)))
        self.insert('systemuser',SystemUserId=self.id(501),FullName=OWNER,IsDisabled=0)
        original=self.post.side_effect
        def conservative(url,headers,payload,**kwargs):
            if payload['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):
                doc=json.loads(payload['messages'][-1]['content'].split('=',1)[1]);kinds={t['kind'] for t in doc['request']['tokens']}
                reply=original(url,headers,payload,**kwargs)
                value=json.loads(reply['choices'][0]['message']['content'])
                if doc['request']['unknown_values'] and not ({'count','owner_role'}&kinds):value['route']='CLARIFY'
                reply['choices'][0]['message']['content']=json.dumps(value)
                return reply
            return original(url,headers,payload,**kwargs)
        self.post.side_effect=conservative

    def test_active_accounts_are_catalog_bound_and_limited_in_both_endpoints(self):
        for stream in (False,True):
            self.calls.clear();r=self.request('فهرست مشتریان فعال',stream)
            self.assertEqual(r['meta']['status'],'done',r['meta'])
            self.assertEqual(r['meta']['entity'],'account');self.assertEqual(len(r['table']['rows']),1)
            sql,params=self.calls[-1];self.assertIn('StateCode',sql);self.assertEqual(params,[0]);self.assertIn('TOP',sql)

    def test_latest_ticket_keeps_creation_order_and_one_row(self):
        for stream in (False,True):
            self.calls.clear();r=self.request('آخرین تیکت',stream)
            self.assertEqual(r['meta']['status'],'done',r['meta'])
            self.assertEqual(self.ids(r),[self.id(5)])
            self.assertIn('TOP 1 ',self.calls[-1][0]);self.assertIn('[CreatedOn] DESC, [IncidentId] DESC',self.calls[-1][0])

    def test_role_then_full_name_completes_the_original_count_without_model_egress(self):
        for stream in (False,True):
            first=self.request('تعداد تیکتهای خانم نمونگی',stream);sid=first['session_id']
            self.assertEqual(first['meta']['reason'],'role_ambiguous',first['meta'])
            role=self.request('مالک',stream,sid)
            self.assertEqual(role['meta']['reason'],'owner_name_confirmation',role['meta'])
            self.assertIn(OWNER,role['meta'].get('name_options',[]))
            self.assertIn(OWNER,role['answer'])
            result=self.request(OWNER,stream,sid)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            expected=self.db.execute('SELECT COUNT(*) FROM dbo.Incident WHERE OwnerId=?',(self.id(501),)).fetchone()[0]
            self.assertEqual(result['table']['rows'],[{'total_count':expected}])
            self.assertEqual(self.calls[-1][1],[self.id(501)])
            for call in self.post.call_args_list:
                self.assertNotIn(OWNER,repr(call.args[2]));self.assertNotIn(self.id(501),repr(call.args[2]))

    def test_unknown_filters_never_turn_into_a_broader_list_or_owner_count(self):
        for stream in (False,True):
            for q in ('فهرست مشتریان فعال با شرط UNKNOWN_CONDITION_SENTINEL',
                      'آخرین تیکت با شرط UNKNOWN_CONDITION_SENTINEL',
                      'تعداد تیکتهای مالک «'+OWNER+'» با شرط UNKNOWN_CONDITION_SENTINEL'):
                self.calls.clear();r=self.request(q,stream)
                self.assertNotEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(self.calls,[])

    def test_provider_failure_invalid_json_and_timeout_are_not_question_ambiguity(self):
        from app.providers.base import ModelServiceError
        original=self.post.side_effect
        for stream in (False,True):
            for error in (ModelServiceError('RATE_LIMITED','SYNTHETIC_SECRET_MESSAGE',429),
                          ModelServiceError('MODEL_TIMEOUT','SYNTHETIC_SECRET_MESSAGE'),None):
                self.calls.clear()
                self.post.side_effect=error if error is not None else lambda *a,**k:dict(choices=[dict(message=dict(content='NOT_JSON'),finish_reason='stop')])
                r=self.request('آخرین تیکت',stream)
                self.assertEqual(r['meta']['status'],'generation_failed',r['meta']);self.assertNotEqual(r['meta']['reason'],'agent_clarification')
                self.assertEqual(self.calls,[])
                events=[json.loads(line) for line in Path(self.service._settings.sql_agent_log_path).read_text(encoding='utf-8').splitlines()]
                self.assertEqual(events[-1]['provider_status'],'failed')
                self.assertNotIn('SYNTHETIC_SECRET_MESSAGE',json.dumps(events,ensure_ascii=False))
        self.post.side_effect=original

    def test_missing_cancelled_foreign_and_duplicate_owner_do_not_count_arbitrarily(self):
        for stream in (False,True):
            a=self.request('تعداد تیکتهای خانم نمونگی',stream);sid=a['session_id']
            self.request('مالک',stream,sid)
            # A different conversation cannot consume this pending selection.
            self.calls.clear();foreign=self.request(OWNER,stream)
            self.assertNotEqual(foreign['meta']['status'],'done');self.assertEqual(self.calls,[])
            self.request('لغو',stream,sid);self.calls.clear();r=self.request(OWNER,stream,sid)
            self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])
            self.db.execute('UPDATE dbo.Incident SET OwnerId=?,OwnerIdName=? WHERE IncidentId=?',(self.id(999),OWNER,self.id(3)))
            self.calls.clear();r=self.request('تعداد تیکتهای مالک «'+OWNER+'»',stream)
            self.assertEqual(r['meta']['reason'],'owner_ambiguous',r['meta'])
            self.assertFalse(any('COUNT_BIG' in sql for sql,_ in self.calls))

    def test_corrected_full_name_is_resolved_again_and_new_request_does_not_reuse_owner(self):
        for stream in (False,True):
            first=self.request('تعداد تیکتهای خانم نمونگی',stream);sid=first['session_id']
            self.request('مالک',stream,sid)
            self.calls.clear();r=self.request('ناهید آزمونگی',stream,sid)
            self.assertEqual(r['meta']['reason'],'owner_not_found',r['meta'])
            self.assertFalse(any('COUNT_BIG' in sql for sql,_ in self.calls))
            self.calls.clear();new=self.request('آخرین تیکت',stream,sid)
            self.assertEqual(new['meta']['status'],'done',new['meta'])
            self.assertNotIn('OwnerId] = ?',self.calls[-1][0])
            self.calls.clear();r=self.request('تعداد تیکتهای مالک «OWNER_NOT_FOUND_SENTINEL»',stream)
            self.assertEqual(r['meta']['reason'],'owner_not_found',r['meta'])
            self.assertFalse(any('COUNT_BIG' in sql for sql,_ in self.calls))

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(Panel(name) for name in Panel.__dict__ if name.startswith('test_'))
if __name__=='__main__':unittest.main()
