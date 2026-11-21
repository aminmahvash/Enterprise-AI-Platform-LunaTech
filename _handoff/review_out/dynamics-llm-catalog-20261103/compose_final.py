from pathlib import Path
out=Path(__file__).parent;s=(out/'accept_live_owner.py').read_text(encoding='utf-8-sig')
s=s.replace("'live-owner-results.json'","'live-final-build.json'").replace('max_http=20','max_http=13').replace('max_provider_estimate=28','max_provider_estimate=18')
s=s.replace(' guard();before=budget.inspect()'," time.sleep(6)\n guard();before=budget.inspect()")
s=s.replace("  for label,q in (('ticket_count'", "  for label,q in (() if stream else (('ticket_count'")
s=s.replace("('entity_typo','تعداد تکیت ها')):", "('entity_typo','تعداد تکیت ها'))):")
s=s.replace("item['result']='BLOCKED' if item['status']!='done' and item['sql']==0 else 'FAIL'", "item['result']='BLOCKED' if item['status']=='unsupported' and item['reason']=='catalog_entity_inactive' and item['sql']==0 and item['external_model_attempts']==0 else 'FAIL'")
(out/'accept_final_build.py').write_text(s,encoding='utf-8')
