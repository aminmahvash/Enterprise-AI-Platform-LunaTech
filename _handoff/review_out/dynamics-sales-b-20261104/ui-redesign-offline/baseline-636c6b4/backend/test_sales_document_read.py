"""Independent SQLite records/oracles; actual parameterized sales builder, no model/network."""
import json,time,unittest
from pathlib import Path
from dataclasses import replace
from test_stage2_owner_tools import OwnerTools
from app.sql_agent import catalog
from app.sql_agent import sales_documents as sales

class SalesReads(OwnerTools):
 def setUp(self):
  super().setUp()
  raw=json.loads(Path('backend/app/schema_catalog.json').read_text(encoding='utf-8'))
  sources={k:dict(v) for k,v in self.snapshot.sources.items()}
  for e in ('quote','quotedetail','salesorder','salesorderdetail','invoice','invoicedetail','product','transactioncurrency'):
   v=next(v for k,v in raw['metadata_only_entities'][e]['variants'].items() if k.endswith('Base'))
   cols=[r['column_name'] for r in v['columns']]
   spec=dict(schema='dbo',physical_name=v['physical_name'],id_column=v['primary_key'][0],columns=cols,
       metadata_status='verified_visible_metadata',column_metadata={r['column_name']:r for r in v['columns']},semantic={},option_values={})
   sources[e]=spec
   kinds={r['column_name']:r.get('data_type') for r in v['columns']}
   self.db.execute('CREATE TABLE dbo.['+spec['physical_name']+'] ('+','.join('['+c+'] '+('INTEGER' if kinds[c] in ('int','smallint','tinyint','bit') else 'NUMERIC' if any(s in c for s in ('Amount','Tax','Quantity','Price')) else 'TEXT') for c in cols)+')')
  edges=[dict(r,pilot_enabled=True) for r in raw['relationships'] if r['name'] in ('lead_qualifying_opportunity','opportunity_quotes','quote_details','opportunity_sales_orders','salesorder_quotes','salesorder_details','opportunity_invoices','salesorder_invoices','invoice_details')]
  grant=replace(self.principal.sql_grant,sources=tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in sources.values()))
  self.snapshot=replace(self.snapshot,sources=sources,relationships=edges,access_grant=grant,owner_decisions={**dict(self.snapshot.owner_decisions),'sales_read_v1':{'enabled':True}},catalog_llm=True)
  self.policy.catalog_snapshot=self.snapshot
  def add(e,**row):
   self.db.execute('INSERT INTO dbo.['+sources[e]['physical_name']+'] ('+','.join('['+c+']' for c in row)+') VALUES ('+','.join('?' for _ in row)+')',list(row.values()))
  self.add=add
  self.db.execute('UPDATE dbo.LeadBase SET QualifyingOpportunityId=? WHERE LeadId=?',[self.id(101),self.id(201)])
  for e,n,num in [('quote',301,'Q-1'),('quote',302,'Q-2'),('salesorder',401,'S-1'),('salesorder',402,'S-2')]:
   key=sources[e]['id_column'];number='QuoteNumber' if e=='quote' else 'OrderNumber'
   add(e,**{key:self.id(n),number:num,'Name':num,'CreatedOn':'2026-11-01 00:00:00','OpportunityId':self.id(101),'TotalAmount':110,'TransactionCurrencyId':self.id(701),**({'QuoteId':self.id(301) if n==401 else None} if e=='salesorder' else {})})
  for n,amount,currency,order,opp,created in [(501,110,701,401,101,'2026-11-01 00:00:00'),(502,25,702,None,101,'2026-11-02 00:00:00'),(503,50,701,401,None,None)]:
   add('invoice',InvoiceId=self.id(n),InvoiceNumber='I-'+str(n),Name='invoice',CreatedOn=created,SalesOrderId=self.id(order) if order else None,OpportunityId=self.id(opp) if opp else None,TotalAmount=amount,TotalTax=10,TotalDiscountAmount=0,FreightAmount=0,TransactionCurrencyId=self.id(currency),CustomerId=self.id(901),CustomerIdType=1)
  for e,n,parent in [('quotedetail',801,301),('salesorderdetail',802,401),('invoicedetail',803,501),('invoicedetail',804,501),('invoicedetail',805,503)]:
   key=sources[e]['id_column'];fk={'quotedetail':'QuoteId','salesorderdetail':'SalesOrderId','invoicedetail':'InvoiceId'}[e]
   add(e,**{key:self.id(n),fk:self.id(parent),'ProductId':self.id(601),'Quantity':1,'ExtendedAmount':55,'TransactionCurrencyId':self.id(701),'LineItemNumber':n})
  add('product',ProductId=self.id(601),Name='Fixture product',ProductNumber='P-1')
  for n,code in [(701,'CUR-X'),(702,'CUR-Y')]:add('transactioncurrency',TransactionCurrencyId=self.id(n),ISOCurrencyCode=code,CurrencyName=code,CurrencyPrecision=2)
  self.calls.clear()
 def proposal(self,entity='invoice',**changes):
  p=dict(route='SQL',entity=entity,operation='list',status='preserve',priority='preserve',sort='created',reference=None,mode='detail',limit=10,relationships=[],name='',role='none',topic_action='continue',clarification='none',pending_action='clear',requested_field='default',date_period='none',date_start='',date_end='');p.update(changes);return p
 def ref(self,e,n):return dict(entity=e,row_ids=[self.id(n)],created=time.time(),semantic_version=self.snapshot.semantic_version or self.snapshot.catalog_version,result_id='fixture-result')
 def run_read(self,p,reference=None):return sales.answer(p,self.snapshot,self.agent._settings,self.executor,'offline-sales',reference=reference,index=0)[0]
 def test_lists_counts_and_latest_have_independent_references(self):
  for e in sales.HEADERS:
   spec=self.snapshot.sources[e]
   expected=[r[0] for r in self.db.execute('SELECT ['+spec['id_column']+'] FROM dbo.['+spec['physical_name']+'] ORDER BY CreatedOn DESC,['+spec['id_column']+'] DESC LIMIT 1')]
   r=self.run_read(self.proposal(e,limit=1));self.assertEqual([x[spec['id_column']] for x in r['table']['rows']],expected)
   count=self.run_read(self.proposal(e,operation='count'));self.assertEqual(count['table']['rows'][0]['total_count'],self.db.execute('SELECT COUNT(*) FROM dbo.['+spec['physical_name']+']').fetchone()[0])
 def test_customer_rank_has_independent_tie_null_and_type_oracle(self):
  from test_stage2_owner_tools import CUSTOMER,OTHER
  # Equal counts for two typed customers, plus an excluded NULL customer.
  self.insert('incident',IncidentId=self.id(60),CustomerId=OTHER,CustomerIdType=1)
  self.insert('incident',IncidentId=self.id(61),CustomerId=OTHER,CustomerIdType=1)
  self.insert('incident',IncidentId=self.id(62),CustomerId=OTHER,CustomerIdType=1)
  self.insert('incident',IncidentId=self.id(63),CustomerId=None,CustomerIdType=1)
  result=self.run_read(self.proposal('incident',operation='customer_ticket_rank'))
  oracle={}
  for customer,kind in self.db.execute('SELECT CustomerId,CustomerIdType FROM dbo.Incident'):
   if customer and kind in (1,2):oracle[(customer,kind)]=oracle.get((customer,kind),0)+1
  highest=max(oracle.values());expected={(key[0],key[1],n) for key,n in oracle.items() if n==highest}
  self.assertEqual({(r['CustomerId'],r['CustomerIdType'],r['ticket_count']) for r in result['table']['rows']},expected)
 def test_bound_notes_and_email_exclude_other_record_type_and_activity(self):
  raw=json.loads(Path('backend/app/schema_catalog.json').read_text(encoding='utf-8-sig'));sources=dict(self.snapshot.sources)
  spec=dict(raw['tables']['activitypointer'],enabled=True,parent_required=True);sources['activitypointer']=spec
  self.db.execute('CREATE TABLE IF NOT EXISTS dbo.ActivityPointerBase ('+','.join('['+c+'] '+('INTEGER' if c.endswith('TypeCode') else 'TEXT') for c in spec['columns'])+')')
  edges=list(self.snapshot.relationships)+[dict(name='fixture_'+source+'_incident',**{'from':source,'from_column':column,'to':'incident','to_column':'IncidentId'},polymorphic=dict(from_type_column=typecol,to_type_value=112),pilot_enabled=True) for source,column,typecol in [('activitypointer','RegardingObjectId','RegardingObjectTypeCode'),('annotation','ObjectId','ObjectTypeCode')]]
  grant=replace(self.principal.sql_grant,sources=tuple((s['schema']+'.'+s['physical_name'],tuple(s['columns'])) for s in sources.values()))
  self.snapshot=replace(self.snapshot,sources=sources,relationships=edges,access_grant=grant,owner_decisions={**dict(self.snapshot.owner_decisions),'bound_activity_read_v1':dict(email_type_code=4202)})
  for n,parent,kind in [(1001,5,4202),(1002,4,4202),(1003,5,4206)]:
   self.db.execute('INSERT INTO dbo.ActivityPointerBase (ActivityId,RegardingObjectId,RegardingObjectTypeCode,ActivityTypeCode,CreatedOn,Subject,Description) VALUES (?,?,?,?,?,?,?)',[self.id(n),self.id(parent),112,kind,'2026-11-01','fixture subject','untrusted fixture data'])
  self.insert('annotation',AnnotationId=self.id(1101),ObjectId=self.id(5),ObjectTypeCode=112,CreatedOn='2026-11-01',NoteText='only current')
  self.insert('annotation',AnnotationId=self.id(1102),ObjectId=self.id(4),ObjectTypeCode=112,CreatedOn='2026-11-01',NoteText='other record')
  for field,key,expected in [('emails','ActivityId',self.id(1001)),('notes','AnnotationId',self.id(1101))]:
   result=self.run_read(self.proposal('incident',requested_field=field,reference='current'),self.ref('incident',5))
   self.assertEqual([r[key] for r in result['meta']['related_tables'][0]['rows']],[expected]);self.assertEqual(result['table']['rows'],[{'IncidentId':self.id(5)}])
 def test_invoice_max_is_company_only_per_currency_with_all_ties(self):
  self.add('invoice',InvoiceId=self.id(504),CustomerId=self.id(902),CustomerIdType=1,TransactionCurrencyId=self.id(701),TotalAmount=110)
  self.add('invoice',InvoiceId=self.id(505),CustomerId=self.id(999),CustomerIdType=2,TransactionCurrencyId=self.id(701),TotalAmount=999999)
  self.add('invoice',InvoiceId=self.id(506),CustomerId=self.id(901),CustomerIdType=1,TransactionCurrencyId=None,TotalAmount=999999)
  result=self.run_read(self.proposal('invoice',operation='max_company_invoice'))
  raw=list(self.db.execute('SELECT InvoiceId,CustomerIdType,TransactionCurrencyId,TotalAmount FROM dbo.InvoiceBase'))
  maxima={}
  for identifier,kind,currency,amount in raw:
   if kind==1 and currency and amount is not None:maxima[currency]=max(maxima.get(currency,amount),amount)
  expected={i for i,k,c,a in raw if k==1 and c and a==maxima[c]}
  self.assertEqual({r['InvoiceId'] for r in result['table']['rows']},expected)
 def test_latest_lead_tool_matches_independent_ordered_reference(self):
  from app.sql_agent.owner_tools import sales_read
  from app.sql_agent.semantic_request import SemanticRequest
  expected=[r[0] for r in self.db.execute('SELECT LeadId FROM dbo.LeadBase ORDER BY CreatedOn DESC,LeadId DESC LIMIT 1')]
  value=sales_read(SemanticRequest(entity='lead',operation='list',limit=1,order_column='CreatedOn'),self.snapshot,self.agent._settings,self.executor,'offline-latest-lead',semantic_request=True)
  self.assertEqual([r['LeadId'] for r in value['table']['rows']],expected)
 def test_customer_info_has_an_independent_exact_identity_reference(self):
  from test_stage2_owner_tools import NAME
  expected=[r[0] for r in self.db.execute('SELECT AccountId FROM dbo.Account WHERE Name=? ORDER BY AccountId',[NAME])]
  value=self.run_read(self.proposal('account',name=NAME,role='customer'))
  self.assertEqual([r['AccountId'] for r in value['table']['rows']],expected)
  self.assertEqual(value['table']['rows'][0]['Name'],NAME)
 def test_empty_lead_lookup_does_not_claim_absence_of_all_opportunities(self):
  self.db.execute('UPDATE dbo.LeadBase SET QualifyingOpportunityId=NULL WHERE LeadId=?',[self.id(201)])
  self.calls.clear();value=self.run_read(self.proposal('opportunity',requested_field='related',reference='current'),self.ref('lead',201))
  self.assertIn('اثبات نشده',value['answer']);self.assertEqual(value['meta']['entity'],'lead')
  self.assertFalse(any('OpportunityBase' in sql for sql,params in self.calls))
 def test_owner_ticket_count_is_independent_of_responder_metric(self):
  from app.sql_agent.local_role_read import answer_owner
  owner=self.id(987)
  self.db.execute('UPDATE dbo.Incident SET OwnerId=?,OwnerIdName=? WHERE IncidentId IN (?,?)',[owner,'OFFLINE_OWNER_SENTINEL',self.id(4),self.id(5)])
  expected=self.db.execute('SELECT COUNT(IncidentId) FROM dbo.Incident WHERE OwnerId=?',[owner]).fetchone()[0]
  value=answer_owner('',self.snapshot,self.agent._settings,self.executor,'offline-owner',resolved_request=dict(role='مالک',name='OFFLINE_OWNER_SENTINEL',count=True,open=False))
  self.assertEqual(value['table']['rows'],[{'total_count':expected}]);self.assertIn('مالک',value['answer'])
 def test_document_details_and_items_are_bound_to_same_id(self):
  for e,n in [('quote',301),('salesorder',401),('invoice',501)]:
   r=sales.detail(self.ref(e,n),0,self.snapshot,self.agent._settings,self.executor,'offline-detail')
   child,fk=sales.HEADERS[e][1:];rows=r['meta']['related_tables'][0]['rows']
   self.assertTrue(rows);self.assertTrue(all(x[fk]==self.id(n) for x in rows))
   expected=self.db.execute('SELECT COUNT(*) FROM dbo.['+self.snapshot.sources[child]['physical_name']+'] WHERE ['+fk+']=?',[self.id(n)]).fetchone()[0]
   self.assertEqual(len(rows),expected);self.assertIn(str(r['table']['rows'][0]['TotalAmount']),r['answer']);self.assertIn('CUR-X',r['answer'])
 def test_header_amount_by_currency_does_not_fan_out(self):
  r=self.run_read(self.proposal(operation='sum'))
  self.assertEqual({x['TransactionCurrencyId']:x['total_amount'] for x in r['table']['rows']},{self.id(701):160,self.id(702):25})
  sql=self.calls[0][0];self.assertNotIn('JOIN',sql.upper());self.assertIn('CUR-X',r['answer']);self.assertIn('160',r['answer'])
 def test_explicit_date_count_excludes_null_and_end(self):
  r=self.run_read(self.proposal(operation='count',date_start='2026-11-01',date_end='2026-11-02'))
  self.assertEqual(r['table']['rows'],[{'total_count':1}]);self.assertIn('>= ?',self.calls[-1][0]);self.assertIn('< ?',self.calls[-1][0])
 def test_related_quote_order_invoice_and_lead(self):
  for origin,n,target,expected in [('quote',301,'salesorder',[401]),('salesorder',401,'invoice',[503,501]),('lead',201,'opportunity',[101])]:
   r=self.run_read(self.proposal(target,requested_field='related',reference='current'),self.ref(origin,n))
   key=self.snapshot.sources[target]['id_column'];self.assertEqual({x[key] for x in r['table']['rows']},{self.id(i) for i in expected})
 def test_all_documents_includes_invoice_with_null_opportunity_via_order(self):
  r=self.run_read(self.proposal('opportunity',requested_field='sales_documents',reference='current'),self.ref('opportunity',101))
  invoices=next(x['rows'] for x in r['meta']['related_tables'] if x['entity']=='invoice')
  self.assertEqual({r['InvoiceId'] for r in invoices},{self.id(501),self.id(502),self.id(503)})
 def test_inactive_relationship_fails_closed(self):
  self.snapshot=replace(self.snapshot,relationships=[r for r in self.snapshot.relationships if r['name']!='salesorder_quotes'])
  with self.assertRaises(catalog.CatalogConfigError):self.run_read(self.proposal('salesorder',requested_field='related',reference='current'),self.ref('quote',301))
 def test_expired_reference_and_revoked_grant_do_not_read(self):
  ref=self.ref('invoice',501);ref['created']-=901
  with self.assertRaises(catalog.CatalogConfigError):sales.detail(ref,0,self.snapshot,self.agent._settings,self.executor,'offline')
  self.assertEqual(self.calls,[])
  self.snapshot=replace(self.snapshot,access_grant=None)
  with self.assertRaises(catalog.SqlAccessDenied):self.run_read(self.proposal())
  self.assertEqual(self.calls,[])
 def test_pending_natural_role_reply_preserves_dates(self):
  from app.sql_agent.conversational_agent import prepare,_resolve_semantic
  from app.services.conversation_flow import TurnPlan
  saved=self.proposal(name='CUSTOMER_SCOPE_SENTINEL',role='none',date_start='2026-11-01',date_end='2026-11-02')
  context={'semantic_pending':dict(slot='role',name=saved['name'],request=saved,question='original',created_turn=1,catalog_version=self.snapshot.catalog_version,semantic_version=self.snapshot.semantic_version)}
  plan=TurnPlan('منظورم مشتری است','DATA',2);request=prepare(plan.question,self.snapshot,plan,context)
  p=self.proposal(reference='pending',role='customer',pending_action='consume')
  resolved=_resolve_semantic(p,request,self.snapshot,plan,context)
  self.assertEqual(resolved.interpreted['date_start'],'2026-11-01');self.assertEqual(resolved.interpreted['date_end'],'2026-11-02')
 def test_document_scope_count_keeps_customer_and_dates(self):
  from app.sql_agent.conversational_agent import prepare,_resolve_semantic
  from app.services.conversation_flow import TurnPlan
  saved=self.proposal(name='CUSTOMER_SCOPE_SENTINEL',role='customer',date_start='2026-11-01',date_end='2026-11-02')
  data,scope=sales.answer(saved,self.snapshot,self.agent._settings,self.executor,'offline-scope')
  context={'dialogue_v1':{'sql':scope,'subject':dict(name=saved['name'],role='customer',entity='invoice')}}
  plan=TurnPlan('تعداد همین‌ها','DATA',2);request=prepare(plan.question,self.snapshot,plan,context)
  resolved=_resolve_semantic(self.proposal(operation='count',reference='scope'),request,self.snapshot,plan,context)
  r=self.run_read(resolved.interpreted);self.assertEqual(r['table']['rows'],[{'total_count':1}]);self.assertEqual(self.calls[-1][1][0],self.id(901))
 def test_at_limit_does_not_claim_complete_items_or_chain(self):
  for n in range(900,925):
   self.add('invoicedetail',InvoiceDetailId=self.id(n),InvoiceId=self.id(501),LineItemNumber=n)
   self.add('quote',QuoteId=self.id(1000+n),OpportunityId=self.id(101),CreatedOn='2026-11-02')
  r=sales.detail(self.ref('invoice',501),0,self.snapshot,self.agent._settings,self.executor,'offline-limit')
  self.assertEqual(len(r['meta']['related_tables'][0]['rows']),20);self.assertTrue(r['meta']['related_tables'][0]['limit_reached']);self.assertIn('کامل‌بودن اقلام',r['answer'])
  r=self.run_read(self.proposal('opportunity',requested_field='sales_documents',reference='current'),self.ref('opportunity',101))
  self.assertIn('والدهای خارج',r['answer'])

def load_tests(loader,tests,pattern):
 return unittest.TestSuite(SalesReads(name) for name in SalesReads.__dict__ if name.startswith('test_'))
if __name__=='__main__':unittest.main()
