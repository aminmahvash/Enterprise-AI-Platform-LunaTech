"""A complete existing customer follow-up cannot become model ambiguity."""
from test_stage2_owner_tools import OwnerTools
from app.sql_agent.owner_tools import customer_read
import json,unittest

class FollowupAdmission(OwnerTools):
 def setUp(self):
  super().setUp();self.service._owner_snapshot_loader=lambda:self.snapshot
  original=self.post.side_effect
  def cautious(*a,**kw):
   result=original(*a,**kw);message=a[2]['messages'][-1]['content']
   if message.startswith('CONVERSATION_REQUEST='):
    doc=json.loads(message.split('=',1)[1]);kinds={t['kind'] for t in doc['request']['tokens']}
    if doc['request']['context']['has_bound_scope'] and not kinds&{'entity'}:
     value=json.loads(result['choices'][0]['message']['content']);value['route']='CLARIFY';result['choices'][0]['message']['content']=json.dumps(value)
   return result
  self.post.side_effect=cautious
 def test_complete_open_sort_row_scope_normal_sse_with_cautious_model(self):
  for stream in (False,True):
   sid=self.start_customer(stream);self.calls.clear()
   r=self.request('فقط بازها',stream,sid);self.assertEqual(r['meta']['status'],'done',r['meta'])
   self.assertEqual(set(self.ids(r)),{self.id(1),self.id(2)})
   self.assertIn('[StateCode] IN (?)',self.calls[-1][0]);self.assertEqual(self.calls[-1][1][-1],0)
   r=self.request('براساس اولویت مرتب کن',stream,sid);self.assertEqual(self.ids(r),[self.id(2),self.id(1)])
   r=self.request('ردیف دوم را توضیح بده',stream,sid);self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(self.ids(r),[self.id(1)])
   state=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
   self.assertEqual(state['row_reference']['row_ids'],[self.id(2),self.id(1)]);self.assertEqual(state['current_record']['index'],1)
   r=self.request('آخرین یادداشتش چیست؟',stream,sid);self.assertEqual(r['meta']['status'],'done',r['meta'])
   sql,params=self.calls[-1];self.assertIn('[ObjectId] = ?',sql);self.assertEqual(params[0],self.id(1))
   self.assertIn('[CreatedOn] DESC, [AnnotationId] DESC',sql);self.assertNotIn('DocumentBody',sql)
 def test_unsupported_followup_or_foreign_session_sends_no_data_sql(self):
  for stream in (False,True):
   sid=self.start_customer(stream)
   for question,session in (('فقط بازها با UNKNOWN_FILTER_SENTINEL',sid),('فقط بازها',None)):
    self.calls.clear();r=self.request(question,stream,session)
    self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])

def load_tests(loader,tests,pattern):return unittest.TestSuite(FollowupAdmission(n) for n in FollowupAdmission.__dict__ if n.startswith('test_'))
if __name__=='__main__':unittest.main()

