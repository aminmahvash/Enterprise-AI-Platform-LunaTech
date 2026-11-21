"""Regression for live sales-total clarification; synthetic owner endpoints only."""
from test_panel_response_repairs import Panel
import json,unittest
from app.sql_agent.owner_scope import catalog_request

class SalesAdmission(Panel):
 def setUp(self):
  super().setUp();original=self.post.side_effect
  def cautious(*a,**kw):
   result=original(*a,**kw)
   if a[2]['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):
    value=json.loads(result['choices'][0]['message']['content']);value['route']='CLARIFY'
    result['choices'][0]['message']['content']=json.dumps(value)
   return result
  self.post.side_effect=cautious
 def test_declared_multiword_alias_plural_keeps_complete_count_in_normal_and_sse(self):
  for stream in (False,True):
   for q in ('تعداد کل فرصتهای فروش','تعداد کل فرصت‌های فروش','تعداد فرصت های فروش','تعداد کل فرصت فروش'):
    with self.subTest(stream=stream,q=q):
     self.assertIsNotNone(catalog_request(q,self.snapshot))
     self.calls.clear();r=self.request(q,stream)
     self.assertEqual(r['meta']['status'],'done',r['meta'])
     expected=self.db.execute('SELECT COUNT(*) FROM dbo.OpportunityBase').fetchone()[0]
     self.assertEqual(r['table']['rows'],[{'total_count':expected}])
     self.assertEqual(len(self.calls),1);sql,params=self.calls[0]
     self.assertIn('COUNT_BIG',sql);self.assertNotIn('JOIN',sql);self.assertEqual(params,[])
 def test_unknown_condition_and_other_entity_never_disappear(self):
  for stream in (False,True):
   for q in ('تعداد فرصتهای فروش با UNKNOWN_FILTER_SENTINEL','تعداد فرصتهای فروش به مبلغ UNKNOWN_AMOUNT_SENTINEL'):
    self.assertIsNone(catalog_request(q,self.snapshot));self.calls.clear();r=self.request(q,stream)
    self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])

def load_tests(loader,tests,pattern):return unittest.TestSuite(SalesAdmission(n) for n in SalesAdmission.__dict__ if n.startswith('test_'))
if __name__=='__main__':unittest.main()
