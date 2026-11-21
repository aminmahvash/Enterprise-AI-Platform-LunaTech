"""Shared LLM semantic contract; all I/O is synthetic in offline bootstrap."""
import unittest,json
from datetime import datetime,timezone,timedelta
from test_owner_browser_replay import Replay
from test_stage2_owner_tools import NAME

class Semantic(Replay):
 def propose(self,**values):
  extras={k:values.pop(k) for k in tuple(values) if k in ('name','role','topic_action','clarification','requested_field','date_period')}
  super().propose(**values)
  self.proposal.update(name='',role='none',topic_action='continue',clarification='none',requested_field='default',date_period='none')
  self.proposal.update(extras)
 def test_name_role_are_model_slots_and_unique_read_has_no_extra_question(self):
  for stream in (False,True):
   self.propose(name=NAME,role='customer',operation='count');self.post.reset_mock();self.calls.clear()
   r=self.request('درخواست های شرکت «'+NAME+'» چندتاست؟',stream)
   self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(list(r['table']['rows'][0].values()),[4])
   self.assertEqual(self.post.call_count,1);self.assertEqual(self.calls[0][1],[NAME])
   self.assertFalse(self.service.session_store.get_conversation_context(r['session_id']).get('semantic_pending'))
 def test_one_context_agreement_and_scope_count_after_name_read(self):
  for stream in (False,True):
   self.propose(name=NAME,role='customer');first=self.request('تیکت های '+NAME+' رو نشون بده',stream);sid=first['session_id']
   self.assertEqual(first['meta']['status'],'done',first['meta'])
   self.propose(reference='scope',operation='count',status='open');self.calls.clear()
   r=self.request('چندتاش بازه؟',stream,sid)
   self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(list(r['table']['rows'][0].values()),[2])
   wire=json.loads(self.wires[-1]['messages'][-1]['content'].split('=',1)[1])
   self.assertTrue(wire['request']['context']['has_bound_scope']);self.assertEqual(wire['request']['context']['entity'],wire['state']['scope']['entity'])
   self.assertEqual(wire['request']['tokens'],[]);self.assertEqual(wire['request']['unknown_values'],0)
   self.assertEqual(wire['current_question'],'چندتاش بازه؟')
 def test_model_cannot_invent_name_or_execute_unsupported_relation(self):
  for stream in (False,True):
   self.propose(name='NOT_IN_QUESTION',role='customer');self.calls.clear()
   r=self.request('تیکت های '+NAME,stream);self.assertEqual(r['meta']['code'],'AGENT_VALUE_INVALID');self.assertEqual(self.calls,[])
   self.propose(route='CLARIFY',entity='account',name=NAME,role='customer',requested_field='phone',clarification='unsupported_relation')
   r=self.request('شماره مدیر شرکت '+NAME+' را بده',stream)
   self.assertEqual(r['meta']['status'],'unsupported');self.assertEqual(self.calls,[])
 def test_raw_incident_contract_uses_tehran_wall_clock_without_source_timezone_claim(self):
  from app.sql_agent.temporal_contract import temporary_incident_bounds
  now=datetime(2026,11,4,6,30,tzinfo=timezone(timedelta(hours=9)))
  lo,hi=temporary_incident_bounds('today',now=now)
  self.assertEqual((lo,hi),(datetime(2026,11,3,20,30),datetime(2026,11,3,21,30)))
  self.assertIsNone(lo.tzinfo);self.assertIsNone(hi.tzinfo)
  self.assertEqual(temporary_incident_bounds('today',now=now.astimezone(timezone.utc)),(lo,hi))
  self.assertEqual(temporary_incident_bounds('yesterday',now=now),(datetime(2026,11,2,20,30),datetime(2026,11,3,20,30)))
  m_lo,m_hi=temporary_incident_bounds('month',now=now);self.assertEqual((m_lo,m_hi),(datetime(2026,10,22,20,30),datetime(2026,11,3,21,30)))
  with self.assertRaises(ValueError):temporary_incident_bounds('unsupported_period',now=now)
 def test_active_semantic_policy_is_the_incident_open_mapping(self):
  from dataclasses import replace
  from app.sql_agent.conversational_agent import prepare
  from app.services.conversation_flow import plan_turn
  snapshot=self.store.apply(self.snapshot);sources={k:dict(v) for k,v in snapshot.sources.items()};sources['incident']['semantic']={**sources['incident']['semantic'],'status_aliases':{}}
  self.policy.catalog_snapshot=replace(snapshot,sources=sources)
  request=prepare('تیکت های باز رو لیست کن',self.policy.catalog_snapshot,plan_turn('تیکت های باز رو لیست کن',{},[],None,1),{})
  self.assertIn('open',request.document()['state']['status_choices']['incident'])
  self.propose(status='open');r=self.request('تیکت های باز رو لیست کن');self.assertEqual(r['meta']['status'],'done',r['meta']);self.assertEqual(len(self.ids(r)),3)
 def test_invalid_role_plan_does_not_create_poisoned_pending_or_destroy_current(self):
  for stream in (False,True):
   first=self.seed(stream);sid=first['session_id'];before=self.service.session_store.get_conversation_context(sid)['dialogue_v1']['current_record']
   self.propose(route='CLARIFY',entity='',name='داینامیکس',clarification='role');self.calls.clear()
   value=self.request('برای درست کردنش در داینامیکس باید چیکار کنم؟',stream,sid)
   self.assertEqual(value['meta']['code'],'AGENT_CLARIFICATION_INVALID');self.assertEqual(self.calls,[])
   after=self.service.session_store.get_conversation_context(sid);self.assertFalse(after.get('semantic_pending'));self.assertEqual(after['dialogue_v1']['current_record'],before)

def load_tests(loader,tests,pattern):return unittest.TestSuite(Semantic(n) for n in Semantic.__dict__ if n.startswith('test_'))
if __name__=='__main__':unittest.main()
