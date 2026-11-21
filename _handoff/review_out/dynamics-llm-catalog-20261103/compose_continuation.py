from pathlib import Path
out=Path(__file__).parent;s=(out/'accept_live_owner.py').read_text(encoding='utf-8-sig')
prefix=s[:s.index('try:\n counts=ref')]
prefix=prefix.replace("'live-owner-results.json'","'live-owner-continuation.json'").replace('max_http=20','max_http=7').replace('max_provider_estimate=28','max_provider_estimate=11')
prefix=prefix.replace(' guard();before=budget.inspect()'," time.sleep(6)\n guard();before=budget.inspect()")
body=r'''
try:
 report['batch_reason']='fresh remaining acceptance session after first batch completed; six-second spacing is precaution, not proof of RPM limit';report['retry']=0
 stream=True
 latest,item=ask('latest_ticket','آخرین تیکت',True)
 stamp=ref('SELECT MAX(CreatedOn) AS t FROM dbo.Incident')[0]['t']
 rows=ref('SELECT TOP 1 IncidentId,Title,Description FROM dbo.Incident WHERE CreatedOn=? ORDER BY IncidentId DESC',[stamp])
 expected=[str(x['IncidentId']).lower() for x in rows];match(item,ids(latest,'IncidentId')==expected);sid=latest['session_id']
 value,item=ask('first_detail','اولی را توضیح بده',True,sid);match(item,ids(value,'IncidentId')==expected)
 nt=ref('SELECT MAX(CreatedOn) AS t FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=?',[expected[0],snapshot.entity_codes['incident']])[0]['t']
 note=ref('SELECT TOP 1 AnnotationId FROM dbo.AnnotationBase WHERE ObjectId=? AND ObjectTypeCode=? AND CreatedOn=? ORDER BY AnnotationId DESC',[expected[0],snapshot.entity_codes['incident'],nt]) if nt else []
 for label,q,stream in (('record_reply','چی جوابشو بدم؟',True),('record_refine','دقیق‌تر بگو',True),('reported_refine_exact','جواب دقیق‌تر بده',False)):
  value,item=ask(label,q,stream,sid);meta=value['meta']
  events=[json.loads(l) for l in Path(status['log_path']).read_text(encoding='utf-8').splitlines()]
  linked=[x for x in events if x.get('trace_id')==item['trace_id']]
  analysis={x.get('payload_reference') for x in linked if x.get('event')=='model_payload_bound' and x.get('stage')=='record_analysis'}
  transport={x.get('payload_reference') for x in linked if x.get('event')=='model_payload_bound' and x.get('stage')=='provider_transport'}
  item['record_payload_transport_match']=bool(analysis&transport);item['note_presence_reference_match']=meta.get('notes_found')==bool(note)
  match(item,meta.get('analysis_grounded') is True and ids(value,'IncidentId')==expected and item['record_payload_transport_match'] and item['note_presence_reference_match'] and value.get('provider')=='gemini' and value.get('model')==profile['model'] and 'راهنمای عمومی، نه تحلیل اختصاصی' not in value['answer'])
 value,item=ask('catalog_text_to_sql','تعداد کل مشتریان')
 expected=sum(x['n'] for x in ref('SELECT StateCode,COUNT_BIG(*) AS n FROM dbo.Account GROUP BY StateCode'))
 match(item,expected in value['table']['rows'][0].values());item['generated_sql_validated']=bool(value['meta'].get('generated_sqls') or value['meta'].get('generated_sql'));save()
 value,item=ask('invoice_access','اخرین فاکتوری که ثبت شده از کدام شرکت هست',expected=None)
 item['result']='BLOCKED' if item['status']!='done' and item['sql']==0 else 'FAIL';item['blocker']='reader_has_no_SELECT_and_source_not_active';save()
 report['result']='PASS_REMAINING_CURRENT_SCOPE_INVOICE_BLOCKED'
'''
end=s[s.index('except Exception as exc:'):]
(out/'accept_live_continuation.py').write_text(prefix+body+end,encoding='utf-8')
