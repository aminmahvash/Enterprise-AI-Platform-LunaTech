import json,pathlib,subprocess,csv,collections,re
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
c=json.loads((root/'backend/app/schema_catalog.json').read_text(encoding='utf-8'));old=json.loads(subprocess.check_output(['git','show','36c7c20:backend/app/schema_catalog.json'],cwd=root));a=json.loads((out/'changed-file-inventory.json').read_text(encoding='utf-8'))
rows=[]
for r in c['relationships']:
 if r in old['relationships']:continue
 info=c['metadata_only_entities'].get(r['from'],{})
 witnesses=[v.get('Name','unnamed') for v in info.get('relationships',[]) if (v.get('source','').lower(),v.get('source_column','').lower(),v.get('target','').lower(),v.get('target_column','').lower())==(r['from'].lower(),r['from_column'].lower(),r['to'].lower(),r['to_column'].lower())]
 fk=[]
 for v in c['tables'].get(r['from'],{}).get('sql_foreign_keys',[]):
  if v.get('column_name','').lower()==r['from_column'].lower() and v.get('target_column','').lower()==r['to_column'].lower():fk.append(v.get('constraint_name'))
 active=all(k in c['tables'] for k in (r['from'],r['to'])) and all(col in c['tables'][key]['columns'] for key,col in ((r['from'],r['from_column']),(r['to'],r['to_column'])))
 rows.append(dict(name=r['name'],source=r['from'],target=r['to'],pilot_enabled=r.get('pilot_enabled'),columns_inside_active_ceiling=active,crm_metadata_witness=witnesses,sql_fk_witness=fk,polymorphic=r.get('polymorphic')))
(out/'relationship-witnesses.json').write_text(json.dumps(rows,indent=2),encoding='utf-8');print(json.dumps(rows))
for x in a:
 if x['path'].startswith('artifacts/'):x['group']='artifact'
 if x['path'].startswith('artifacts/') and x['path'].endswith('.py'):x['recommendation']='Quarantine/archive after owner review; do not execute automatically; content unchanged in review'
 elif x['group']=='artifact':x['recommendation']='Historical output; not proof of current acceptance; retain pending data/provenance review'
 elif x['group']=='temporary_or_misc':x['recommendation']='Review stale duplicate/output separately; do not delete in Stage 1'
 else:x['recommendation']='See detailed report source-file review'
with (out/'file-review-inventory.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=['path','tracked','commits','group','flags','candidate_lines','recommendation']);w.writeheader();w.writerows(a)
print('GROUPS',dict(collections.Counter(x['group'] for x in a)))
print('changed_artifact_scripts',[x['path'] for x in a if x['path'].startswith('artifacts/') and x['path'].endswith('.py')])
