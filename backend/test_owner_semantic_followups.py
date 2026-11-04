"""Reported browser turns through the owner normal/SSE shared entry; no live I/O."""
import json,unittest
from dataclasses import replace
from datetime import date,datetime,timezone
from unittest.mock import patch
from test_owner_llm_response import OwnerLLM
from test_stage2_owner_tools import NAME

class Followups(OwnerLLM):
 def setUp(self):
  super().setUp();self.proposal=None;self.wires=[];original=self.post.side_effect
  def model(url,headers,payload,**kw):
   text=payload['messages'][-1]['content'];self.wires.append(payload)
   if text.startswith('CONVERSATION_REQUEST=') and self.proposal:
    proposal=dict(self.proposal)
    # A conservative delegate obeys a claimed complete clarification tool.
    # The real failed typo took this path; a candidate is not that contract.
    if proposal['route']=='CONCEPT' and json.loads(text.split('=',1)[1])['state'].get('local_contract')=='clarification':proposal['route']='CLARIFY'
    if proposal['route']=='CAPABILITIES' and '' not in payload['response_format']['json_schema']['schema']['properties']['entity']['enum']:
     proposal.update(route='CONCEPT',entity='incident')
    return dict(choices=[dict(message=dict(content=json.dumps(proposal)),finish_reason='stop')],model='fixture-model')
   return original(url,headers,payload,**kw)
  self.post.side_effect=model
 def propose(self,**values):
  self.proposal=dict(route='SQL',entity='incident',operation='list',status='preserve',priority='preserve',sort='none',reference='none',mode='detail',limit='preserve',relationships=[]);self.proposal.update(values)
 def seed(self,stream):
  self.proposal=None;value=self.request('تیکتهای باز',stream);self.assertEqual(value['meta']['status'],'done',value['meta'])
  self.request('تیکت اولی را توضیح بده',stream,value['session_id']);return value
 def test_reply_and_owner_field_variants_preserve_reference_normal_sse(self):
  for stream in (False,True):
   first=self.seed(stream);sid=first['session_id'];identifier=self.ids(first)[0]
   for mode,forms in (('advice',('چه جوابی بهش بدم؟','چه پاسخی به این تیکت بدهم؟','چه جوابی به تکیت اولی بدهم؟')),
      ('owner',('مالک تیکت اولی کیست؟','مسئول اولین تیکت چه کسی است؟','مالک تکیت اولی کیه؟')),
      ('advice',('چه جوابی به تیکت اولی بدهم؟','برای اولین تیکت پاسخ پیشنهاد کن','چه پاسخی به تکیت اولی بدهم؟'))):
    for q in forms:
     with self.subTest(stream=stream,q=q):
      self.propose(reference='row:1' if 'اول' in q else 'current',mode=mode);self.calls.clear()
      value=self.request(q,stream,sid);self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(self.ids(value),[identifier])
      if mode=='advice':self.assertTrue(value['meta']['analysis_grounded']);self.assertEqual(len(self.calls),2)
      else:self.assertEqual(value['meta']['answer_type'],'detail');self.assertIn('OwnerIdName',value['table']['columns']);self.assertNotIn('Description',value['table']['columns'])
      state=self.service.session_store.get_conversation_context(sid)['dialogue_v1'];self.assertEqual(state['row_reference']['row_ids'],self.ids(first));self.assertEqual(state['current_record']['index'],0)
 def test_concept_capabilities_and_union_variants(self):
  self.insert('opportunity',OpportunityId=self.id(109),Name='CANCELLED',StatusCode=4)
  for stream in (False,True):
   for q in ('فرصت برنده یعنی چی','منظور از فرصت برنده چیست؟','فرصت برنده یعین چی؟'):
    self.propose(route='CONCEPT',entity='opportunity');self.calls.clear();value=self.request(q,stream)
    self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(value['meta']['response_source'],'catalog_concept');self.assertEqual(self.calls,[]);self.assertIn('StatusCode',value['answer'])
   for q in ('از چه جدول هایی میتونم سوال بپرسم؟','چه اطلاعاتی را پشتیبانی می‌کنی؟','از چه جدول هایی میتونم سوال بپرسمم؟'):
    self.propose(route='CAPABILITIES',entity='');self.calls.clear();value=self.request(q,stream)
    self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(value['meta']['response_source'],'catalog_capabilities');self.assertEqual(self.calls,[]);self.assertIn('فاکتور',value['answer'])
   for q in ('فرصت های باز و برنده را لیست کن','فهرست فرصت‌های برنده یا باز را نشان بده','فرصت های باز و برنده را لیستت کن'):
    self.propose(entity='opportunity',status='StatusCode:1,2,3');self.calls.clear();value=self.request(q,stream)
    self.assertEqual(value['meta']['status'],'done',(q,value['meta']));self.assertEqual(set(str(next(v for k,v in r.items() if k.replace('_','').casefold()=='opportunityid')) for r in value['table']['rows']),{self.id(101),self.id(102),self.id(103)},(q,value['table']))
    self.assertIn('باز یا برنده',value['answer']);sql,params=self.calls[-1];self.assertEqual(set(params),{1,2,3});self.assertIn(' IN ',sql)
 def test_pending_role_completion_and_invalid_pending_recovery(self):
  for stream in (False,True):
   for q in ('تعداد تیکتهای '+NAME,'چند تیکت '+NAME+' داریم؟','تعداد تکیتهای '+NAME):
    self.proposal=None;first=self.request(q,stream);self.assertEqual(first['meta']['reason'],'role_ambiguous')
    sid=first['session_id'];self.calls.clear();value=self.request('مشتری',stream,sid)
    self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(value['table']['rows'],[dict(total_count=4)]);self.assertEqual(self.calls[-1][1],[self.id(901),1])
   context=self.service.session_store.get_conversation_context(sid);context['semantic_pending']=dict(question='مالک تیکت اولی کیست؟',name='',entity='incident',slot='role',catalog_version=self.snapshot.catalog_version,semantic_version=self.store.apply(self.snapshot).semantic_version,created_turn=self.service.session_store.current_version(sid))
   self.service.session_store.commit_context(sid,context,self.service.session_store.current_version(sid));self.calls.clear();self.post.reset_mock()
   value=self.request('مشتری',stream,sid);self.assertEqual(value['meta']['reason'],'pending_value_missing');self.assertEqual(self.calls,[]);self.post.assert_not_called()
 def test_lead_owner_is_understood_but_not_invented(self):
  for stream in (False,True):
   for q in ('اخرین سرنخ از کیست؟','نام شرکت و مالک آخرین سرنخ چیست؟','اخرین سرنخ از کیه؟'):
    self.propose(entity='lead',mode='owner',sort='created',limit='limit:1');self.calls.clear()
    # The explicit latest noun supplies the server-declared one-row limit.
    self.proposal['limit']='preserve'
    value=self.request(q,stream);self.assertEqual(value['meta']['status'],'unsupported',value['meta']);self.assertEqual(value['meta']['reason'],'owner_field_unavailable');self.assertEqual(self.calls,[])
 def test_record_writer_incomplete_diagnostic_and_fail_closed(self):
  from app.sql_agent import trace
  for stream in (False,True):
   first=self.seed(stream);self.propose(reference='current',mode='advice');original=self.post.side_effect
   def incomplete(*args,**kwargs):
    result=original(*args,**kwargs)
    if not args[2]['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):
     result=dict(choices=[dict(message=dict(content=''),finish_reason='length')],usage=dict(completion_tokens=1800,completion_tokens_details=dict(reasoning_tokens=1800)))
    return result
   self.post.side_effect=incomplete
   try:
    with patch.object(trace,'event',wraps=trace.event) as events:value=self.request('چه جوابی بهش بدم؟',stream,first['session_id'])
   finally:self.post.side_effect=original
   self.assertEqual(value['meta']['status'],'generation_failed');self.assertEqual(value['meta']['code'],'RECORD_ANALYSIS_INCOMPLETE')
   evidence=[c.kwargs for c in events.call_args_list if len(c.args)>1 and c.args[1]=='record_analysis_result']
   self.assertEqual(evidence,[dict(stage='record_analysis',finish_reason='length',output_chars=0,output_tokens=1800,reasoning_tokens=1800)])
  writers=[p for p in self.wires if not p['messages'][-1]['content'].startswith('CONVERSATION_REQUEST=') and '"record"' in p['messages'][-1]['content']]
  self.assertEqual(len(writers),2);self.assertTrue(all(p['max_tokens']==3200 for p in writers))
 def test_metadata_topic_switch_clears_pending_without_cross_session_leak(self):
  for stream in (False,True):
   self.proposal=None;first=self.request('تعداد تیکتهای '+NAME,stream);sid=first['session_id']
   self.assertEqual(first['meta']['reason'],'role_ambiguous')
   other=self.request('تعداد تیکتهای '+NAME,stream)['session_id']
   self.propose(route='CAPABILITIES',entity='');value=self.request('از چه جدول هایی میتونم سوال بپرسم؟',stream,sid)
   self.assertEqual(value['meta']['status'],'done');self.assertNotIn('semantic_pending',self.service.session_store.get_conversation_context(sid))
   self.assertIn('semantic_pending',self.service.session_store.get_conversation_context(other))
 def test_no_annotation_fact_is_explicit_even_if_writer_omits_it(self):
  for stream in (False,True):
   first=self.seed(stream);self.db.execute('DELETE FROM dbo.AnnotationBase');self.propose(reference='row:1',mode='advice');original=self.post.side_effect
   def writer(*args,**kwargs):
    if args[2]['messages'][-1]['content'].startswith('CONVERSATION_REQUEST='):return original(*args,**kwargs)
    doc=json.loads(args[2]['messages'][-1]['content']);self.assertEqual(doc['note_state'],'no_annotation');self.assertEqual(doc['latest_notes'],[])
    return dict(choices=[dict(message=dict(content='SYNTHETIC_GROUNDED_REPLY'),finish_reason='stop')],model='fixture-model')
   self.post.side_effect=writer
   try:value=self.request('برای اولین تیکت پاسخ پیشنهاد کن',stream,first['session_id'])
   finally:self.post.side_effect=original
   self.assertEqual(value['meta']['status'],'done');self.assertFalse(value['meta']['notes_found']);self.assertIn('این رکورد یادداشت ندارد',value['answer']);self.assertIn('SYNTHETIC_GROUNDED_REPLY',value['answer'])
 def test_role_candidate_does_not_preempt_concept_understanding(self):
  for stream in (False,True):
   self.propose(route='CONCEPT',entity='opportunity');value=self.request('فرصت برنده یعین چی؟',stream)
   self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(value['meta']['response_source'],'catalog_concept')
   wire=json.loads(self.wires[-1]['messages'][-1]['content'].split('=',1)[1]);self.assertEqual(wire['state']['local_contract'],'clarification_candidate')
 def test_grammatical_operator_edits_preserve_literal_names(self):
  from app.core.text_normalization import normalize_question_spelling
  for typo in ('یعین','یغنی','یعن'):
   self.assertEqual(normalize_question_spelling('فرصت برنده '+typo+' چی؟'),'فرصت برنده یعنی چی؟')
  for q in ('تعداد تیکتهای شرکت یعین چی','فرصت «یعین» چی؟','تیکت با نام یعن چی','فرصت یعین','تعداد تیکتهای یعین چی'):
   self.assertEqual(normalize_question_spelling(q),q)
 def test_capabilities_can_leave_prior_record_entity_in_normal_sse(self):
  for stream in (False,True):
   first=self.seed(stream);self.propose(route='CONCEPT',entity='opportunity')
   self.request('فرصت برنده یعنی چی',stream,first['session_id'])
   self.propose(route='CAPABILITIES',entity='');self.calls.clear()
   value=self.request('از چه جدول هایی میتونم سوال بپرسم؟',stream,first['session_id'])
   self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(value['meta']['response_source'],'catalog_capabilities');self.assertEqual(self.calls,[])
   self.assertIn('',self.wires[-1]['response_format']['json_schema']['schema']['properties']['entity']['enum'])
 def test_record_constraints_no_current_expiry_and_missing_record(self):
  for stream in (False,True):
   self.propose(route='CLARIFY');self.calls.clear();value=self.request('چه جوابی بهش بدم؟',stream)
   self.assertEqual(value['meta']['reason'],'current_record_missing');self.assertEqual(self.calls,[])
   first=self.seed(stream);sid=first['session_id'];original_ids=self.ids(first)
   self.propose(reference='current',mode='advice');self.calls.clear()
   value=self.request('برای تیکت شرکت «OTHER_PRIVATE_VALUE» چه جوابی بدهم؟',stream,sid)
   self.assertNotEqual(value['meta']['status'],'done');self.assertEqual(self.calls,[])
   self.propose(route='GENERAL_CHAT');self.calls.clear()
   value=self.request('چه جوابی بهش بدم؟',stream,sid);self.assertEqual(value['meta']['code'],'AGENT_RECORD_CONTEXT_REQUIRED');self.assertEqual(self.calls,[])
   self.propose(reference='current',mode='advice');self.db.execute('DELETE FROM dbo.Incident WHERE IncidentId=?',[original_ids[0]])
   value=self.request('چه جوابی بهش بدم؟',stream,sid);self.assertNotEqual(value['meta']['status'],'done')
   self.assertEqual(self.service.session_store.get_conversation_context(sid)['dialogue_v1']['row_reference']['row_ids'],original_ids)
   # Expired pending is distinct from an invalid payload or a provider error.
   context=self.service.session_store.get_conversation_context(sid);context['semantic_pending']=dict(question='تعداد تیکتهای '+NAME,name=NAME,entity='incident',slot='role',catalog_version=self.snapshot.catalog_version,semantic_version=self.store.apply(self.snapshot).semantic_version,created_turn=self.service.session_store.current_version(sid)-10)
   self.service.session_store.commit_context(sid,context,self.service.session_store.current_version(sid));self.calls.clear();self.post.reset_mock()
   value=self.request('مشتری',stream,sid);self.assertEqual(value['meta']['reason'],'pending_expired');self.assertEqual(self.calls,[]);self.post.assert_not_called()

 def test_explicit_unique_ticket_field_binds_current_for_normal_sse_writer(self):
  ticket='CAS-00005-ZZZZZZ'
  self.db.execute('UPDATE dbo.Incident SET TicketNumber=? WHERE IncidentId=?',[ticket,self.id(5)])
  for stream in (False,True):
   for template in ('وضعیت تیکت {ticket}','وضعیت تیکت {ticket} چیست؟','وضعیت تیکت {ticket} را نمایش بده'):
    self.propose();value=self.request(template.format(ticket=ticket),stream);sid=value['session_id']
    self.assertEqual(value['meta']['status'],'done',value['meta']);self.assertEqual(self.ids(value),[self.id(5)])
    state=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
    self.assertEqual(state['row_reference']['row_ids'],[self.id(5)])
    self.assertEqual(state['current_record'],dict(result_id=state['row_reference']['result_id'],index=0))
    for question in ('چه جوابی بهش بدم؟','جواب دقیق‌تر بده'):
     self.propose(reference='current',mode='advice');self.calls.clear()
     reply=self.request(question,stream,sid)
     self.assertEqual(reply['meta']['status'],'done',reply['meta']);self.assertTrue(reply['meta']['analysis_grounded'])
     self.assertTrue(reply['meta']['notes_found']);self.assertEqual(self.ids(reply),[self.id(5)])
     self.assertEqual(self.calls[-1][1],[self.id(5),self.snapshot.entity_codes['incident']])
     self.assertEqual(self.analysis_payloads[-1]['detail_requested'],'دقیق' in question)
     self.assertIn('LATEST_NOTE_SENTINEL',self.analysis_payloads[-1]['latest_notes'][0]['NoteText'])

 def test_duplicate_explicit_ticket_field_never_creates_current(self):
  ticket='CAS-00005-ZZZZZZ'
  self.db.execute('UPDATE dbo.Incident SET TicketNumber=? WHERE IncidentId IN (?,?)',[ticket,self.id(1),self.id(5)])
  for stream in (False,True):
   self.propose();value=self.request('وضعیت تیکت '+ticket,stream)
   self.assertEqual(value['meta']['reason'],'ticket_number_ambiguous',value['meta'])
   state=self.service.session_store.get_conversation_context(value['session_id'])['dialogue_v1']
   self.assertFalse(state.get('current_record'));self.assertFalse(state.get('row_reference'))

class DateEndpoint(Followups):
 def test_verified_fixture_date_filters_and_unverified_real_contract(self):
  import sqlite3
  previous=dict(self.sqlite_adapters())
  self.addCleanup(lambda:(__import__('sqlite3').adapters.clear(),__import__('sqlite3').adapters.update(previous)))
  sqlite3.register_adapter(datetime,lambda v:v.isoformat())
  dates=('2026-11-02T20:29:59','2026-11-02T20:30:00','2026-11-03T20:29:59','2026-11-03T20:30:00','2026-11-04T00:00:00')
  for n,stamp in enumerate(dates,1):self.db.execute('UPDATE dbo.Incident SET CreatedOn=? WHERE IncidentId=?',(stamp,self.id(n)))
  for stream in (False,True):
   for q in ('امروز چند تیکت ثبت شده؟','تعداد تیکت های امروز','امروز چند تیکت ثتب شده؟'):
    self.propose(operation='count');self.calls.clear()
    with patch('app.services.timefilter.tehran_today',return_value=date(2026,11,3)):value=self.request(q,stream)
    self.assertEqual(value['meta']['reason'],'date_configuration_unverified');self.assertEqual(self.calls,[])
  # Synthetic technical proof only, not a claim about the real Incident view.
  sources=dict(self.snapshot.sources);spec=dict(sources['incident']);spec['crm_semantics']=dict(spec['crm_semantics'],timezone='UTC');sources['incident']=spec
  self.snapshot=replace(self.snapshot,sources=sources);self.store.base=replace(self.store.base,sources=sources)
  for stream in (False,True):
   for q in ('امروز چند تیکت ثبت شده؟','تعداد تیکت های امروز','امروز چند تیکت ثتب شده؟'):
    self.propose(operation='count');self.calls.clear()
    with patch('app.services.timefilter.tehran_today',return_value=date(2026,11,3)):value=self.request(q,stream)
    self.assertEqual(value['meta']['status'],'done',(q,value['meta']))
    expected=sum(datetime(2026,11,2,20,30)<=datetime.fromisoformat(s)<datetime(2026,11,3,20,30) for s in dates)
    self.assertEqual(list(value['table']['rows'][0].values()),[expected]);sql,params=self.calls[-1];self.assertIn('>=',sql);self.assertIn('<',sql)
    actual=[v.isoformat() if isinstance(v,datetime) else str(v) for v in params];self.assertEqual(actual,['2026-11-02T20:30:00','2026-11-03T20:30:00'])
 @staticmethod
 def sqlite_adapters():return __import__('sqlite3').adapters

class Calendar(unittest.TestCase):
 def test_whole_tehran_periods_and_half_open_utc(self):
  from app.services.timefilter import text_range
  from app.sql_agent.temporal_contract import utc_bounds
  for q,start,end in (('امروز',date(2026,11,3),date(2026,11,4)),('این هفته',date(2026,10,31),date(2026,11,7)),('این ماه',date(2026,10,23),date(2026,11,22))):
   value=text_range(q,today=date(2026,11,3),whole_period=True);self.assertEqual((value.start,value.end),(start,end))
   lo,hi=utc_bounds(value);self.assertLess(lo,hi);self.assertEqual(lo.hour,20);self.assertEqual(lo.minute,30)
  # Tehran historical daylight saving must come from tzdata, not a fixed offset.
  value=text_range('امروز',today=date(2021,7,1),whole_period=True);lo,hi=utc_bounds(value);self.assertEqual(lo.hour,19);self.assertEqual(lo.minute,30)
 def test_created_display_once_and_no_owner_decision_as_UTC_proof(self):
  from app.sql_agent.temporal_contract import display_created
  spec={'crm_semantics':{'timezone':'UTC'}}
  one=display_created('2026-02-03T08:17:21',spec);self.assertEqual(one,'2026-02-03T11:47:21+03:30');self.assertEqual(display_created(one,spec),one)
  self.assertEqual(display_created('2026-02-03T08:17:21',{'owner_decisions':{'timezone':'UTC'}}),'2026-02-03T08:17:21')
  from app.sql_agent.catalog import get_active_sources
  snapshot=get_active_sources();self.assertEqual(snapshot.owner_decisions['source'],'owner_decision')
  self.assertNotEqual(snapshot.sources['incident'].get('crm_semantics',{}).get('timezone'),'UTC')
 def test_provider_schema_error_has_safe_class_and_no_adapter_retry(self):
  from app.providers.openai import OpenAIProvider
  from app.core.config import Settings
  from app.providers.base import ModelServiceError
  from unittest.mock import Mock
  from app.sql_agent.trace import measured_request
  provider=OpenAIProvider(Settings(_env_file=None),model='fixture',api_key='SYNTHETIC',base_url='https://api.groq.com/openai/v1')
  client=Mock();client.__enter__=Mock(return_value=client);client.__exit__=Mock(return_value=False)
  response=Mock(status_code=400);response.json.return_value=dict(error=dict(code='json_validate_failed',failed_generation='PRIVATE_PAYLOAD_SENTINEL'));client.post.return_value=response
  with patch('app.providers.openai.httpx.Client',return_value=client),measured_request('schema-error-fixture') as counts:
   with self.assertRaises(ModelServiceError) as caught:provider.generate('SYNTHETIC',json_mode=True,json_schema=dict(name='test',schema={'type':'object'}))
   self.assertEqual(caught.exception.code,'MODEL_JSON_INVALID');self.assertNotIn('PRIVATE',str(caught.exception));self.assertEqual(counts['external_model_attempts'],1);client.post.assert_called_once()

def load_tests(loader,tests,pattern):return unittest.TestSuite([loader.loadTestsFromTestCase(Calendar),*[Followups(n) for n in Followups.__dict__ if n.startswith('test_')],DateEndpoint('test_verified_fixture_date_filters_and_unverified_real_contract')])
if __name__=='__main__':unittest.main()
