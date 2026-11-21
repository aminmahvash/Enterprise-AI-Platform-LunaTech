"""Owner utterance classes via real owner normal/SSE, synthetic SQL/transport."""
import unittest
from test_owner_semantic_followups import Followups
from test_stage2_owner_tools import NAME

class Replay(Followups):
 def test_intent_and_reference_are_independent(self):
  for stream in (False,True):
   self.propose();first=self.request('تیکت های باز رو لیست کن',stream);sid=first['session_id']
   self.assertEqual(first['meta']['status'],'done',first['meta'])
   self.propose(reference='row:1');row=self.request('اولی چیه؟',stream,sid)
   self.assertEqual(row['meta']['status'],'done',row['meta']);self.assertEqual(self.ids(row),self.ids(first)[:1])
   for q in ('برای درست کردنش در داینامیکس باید چیکار کنم؟','چقدر طول میکشه تا این رو درستش کنم؟'):
    self.propose(reference='current',mode='advice');self.calls.clear();r=self.request(q,stream,sid)
    self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertTrue(r['meta']['analysis_grounded'])
    self.assertEqual(self.ids(r),self.ids(row));self.assertEqual(len(self.calls),2)

 def test_colloquial_request_words_never_pollute_exact_customer_bind(self):
  for stream in (False,True):
   self.propose();r=self.request('تیکت های '+NAME+' رو نشون بده',stream);sid=r['session_id']
   self.assertEqual(r['meta']['reason'],'role_ambiguous')
   pending=self.service.session_store.get_conversation_context(sid)['semantic_pending']
   self.assertEqual(pending['name'],NAME)
   self.calls.clear();r=self.request('مشتری',stream,sid)
   self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(len(self.ids(r)),4)
   self.assertEqual(r['meta']['intent'],'DATA');self.assertEqual(self.calls[0][1],[NAME])

 def test_customer_scope_pronoun_count_is_not_a_new_name(self):
  for stream in (False,True):
   self.propose();sid=self.start_customer(stream)
   self.propose(reference='scope',operation='count',status='open');self.calls.clear()
   r=self.request('چندتا از تیکت هاش بازه؟',stream,sid)
   self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(list(r['table']['rows'][0].values()),[2])
   self.assertEqual(self.calls[-1][1][:2],[self.id(901),1]);self.assertIn('StateCode',self.calls[-1][0])
   self.assertFalse(self.service.session_store.get_conversation_context(sid).get('semantic_pending'))

 def test_number_clarifies_projection_and_detaches_prior_ticket(self):
  for stream in (False,True):
   first=self.seed(stream);sid=first['session_id'];self.calls.clear()
   self.propose(route='CLARIFY',entity='account',mode='number')
   r=self.request('شماره های شرکت '+NAME+' رو بده',stream,sid)
   self.assertEqual(r['meta']['reason'],'number_kind_ambiguous',r['meta']);self.assertEqual(self.calls,[])
   ctx=self.service.session_store.get_conversation_context(sid)
   self.assertFalse(ctx['dialogue_v1'].get('current_record'));self.assertFalse(ctx['dialogue_v1'].get('row_reference'))
   self.propose(route='CLARIFY',entity='account',mode='number',reference='pending',role='customer')
   self.post.reset_mock();r=self.request('مشتری',stream,sid)
   self.assertEqual(r['meta']['reason'],'number_kind_ambiguous');self.post.assert_called_once();self.assertEqual(self.calls,[])

 def test_successful_customer_envelope_satisfies_ui_contract(self):
  for stream in (False,True):
   self.propose();r=self.request('تیکتهای شرکت «'+NAME+'»',stream)
   self.assertEqual(r['meta']['status'],'done');self.assertEqual(r['meta'].get('intent'),'DATA')
   self.assertTrue(r['meta']['query_executed']);self.assertEqual(r['meta']['row_count'],len(r['table']['rows']))

 def test_owner_chain_one_session_recovers_after_clarification(self):
  chain=(('سلام',dict(route='GENERAL_CHAT',entity='')),
   ('تیکت های باز رو لیست کن',{}),('اولی چیه؟',dict(reference='row:1')),('اولی را توضیح بده',dict(reference='row:1')),
   ('برای درست کردنش در داینامیکس باید چیکار کنم؟',dict(reference='current',mode='advice')),
   ('چقدر طول میکشه تا این رو درستش کنم؟',dict(reference='current',mode='advice')),
   ('شماره های شرکت '+NAME+' رو بده',dict(route='CLARIFY',entity='account',mode='number')),('مشتری',dict(route='CLARIFY',entity='account',mode='number',reference='pending',role='customer')),
   ('شماره یی که برای مدیر '+NAME+' هست را بده',dict(route='CLARIFY',entity='account',mode='number')),
   ('تیکت های '+NAME+' رو نشون بده',{}),('مشتری',dict(route='CLARIFY',entity='',clarification='missing_pending')),('تیکت های '+NAME,{}),('مشتری',dict(route='CLARIFY',entity='',clarification='missing_pending')),
   ('چندتا از تیکت هاش بازه؟',dict(reference='scope',operation='count',status='open')),('مشتری',dict(route='CLARIFY',entity='',clarification='missing_pending')),
   ('اخریش چی بود؟؟',dict(route='CLARIFY',mode='last')),
   ('PERSON_SENTINEL چند تیکت جواب داده؟',dict(operation='count',clarification='unsupported_metric')))
  for stream in (False,True):
   sid=None
   for index,(q,proposal) in enumerate(chain,1):
    with self.subTest(stream=stream,turn=index):
     self.propose(**proposal);self.calls.clear();r=self.request(q,stream,sid);sid=r['session_id']
     self.assertIn(r['meta']['status'],('done','clarify','unsupported'),r['meta'])
     if r['meta']['status']=='unsupported':self.assertIn(r['meta']['reason'],('response_relationship_unverified','unsupported_relation','unsupported_metric'))
     if index in (5,6):self.assertTrue(r['meta']['analysis_grounded']);self.assertEqual(self.ids(r),[self.id(5)])
     if index in (10,12):self.assertEqual(len(self.ids(r)),4);self.assertEqual(self.calls[0][1],[NAME]);self.assertNotIn('clarification_options',r['meta'])
     if index in (11,13):self.assertEqual(r['meta']['reason'],'semantic_ambiguity');self.assertEqual(self.calls,[])
     if index==14:self.assertEqual(list(r['table']['rows'][0].values()),[2])
     if index==16:self.assertEqual(r['meta']['reason'],'last_reference_ambiguous');self.assertEqual(self.calls,[])
     if r['meta'].get('source_type')=='prepared_sql' and r['meta']['status']=='done':self.assertEqual(r['meta']['intent'],'DATA')

 def test_number_pending_expiry_does_not_poison_next_question(self):
  for stream in (False,True):
   self.propose(route='CLARIFY',entity='account',mode='number');r=self.request('شماره های شرکت '+NAME+' رو بده',stream)
   sid=r['session_id'];ctx=self.service.session_store.get_conversation_context(sid);ctx['semantic_pending']['created_turn']-=20
   self.service.session_store.commit_context(sid,ctx,self.service.session_store.current_version(sid));self.post.reset_mock();self.calls.clear()
   self.propose(route='CLARIFY',entity='',clarification='missing_pending')
   r=self.request('مشتری',stream,sid);self.assertEqual(r['meta']['reason'],'pending_expired');self.post.assert_called_once();self.assertEqual(self.calls,[])
   self.propose();r=self.request('تیکت های باز رو لیست کن',stream,sid);self.assertEqual(r['meta']['status'],'done',r['meta'])

 def test_literal_names_and_unknown_scope_constraints_are_preserved(self):
  from app.sql_agent.semantic_request import parse_request
  from app.services.question_router import QuestionRouter
  for literal in ('رو','نشون','نمونه نشون بده'):
   matched=QuestionRouter._match_incident_company('تیکتهای شرکت «'+literal+'» را نشان بده')
   self.assertEqual(matched['name'],literal)
  for stream in (False,True):
   self.propose();sid=self.start_customer(stream)
   self.propose(reference='scope',operation='count',status='open');self.calls.clear()
   r=self.request('تعداد تیکت های شرکت «OTHER_PRIVATE_SENTINEL» باز',stream,sid)
   self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])
   other=self.request('سلام',stream)['session_id'];self.calls.clear()
   self.propose(reference='scope',operation='count',status='open')
   r=self.request('چندتا از تیکت هاش بازه؟',stream,other)
   self.assertNotEqual(r['meta']['status'],'done');self.assertEqual(self.calls,[])

def load_tests(loader,tests,pattern):return unittest.TestSuite(Replay(n) for n in Replay.__dict__ if n.startswith('test_'))
if __name__=='__main__':unittest.main()
