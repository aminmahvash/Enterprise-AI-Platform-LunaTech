import json,pathlib,subprocess,ast,hashlib
root=pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');out=pathlib.Path(__file__).resolve().parent
old=json.loads(subprocess.check_output(['git','show','36c7c20:backend/app/schema_catalog.json'],cwd=root))
source=subprocess.check_output(['git','show','36c7c20:backend/app/sql_agent/semantic_catalog.py'],cwd=root).decode('utf-8')
module=ast.parse(source);deps=next(ast.literal_eval(n.value) for n in ast.walk(module) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='dependencies' for t in n.targets))
def shape(s):return {k:dict(schema=v.get('schema'),physical_name=v['physical_name'],columns=list(v['columns'])) for k,v in s.items()}
base=dict(sources=shape({k:v for k,v in old['tables'].items() if v.get('enabled',True)}),
          effective_sources=shape({k:v for k,v in old['tables'].items() if k in deps and v.get('enabled',True)}),
          relationships=[r for r in old['relationships'] if r.get('pilot_enabled') and r['from'] in deps and r['to'] in deps],
          pending={k:dict(enabled=v.get('enabled'),physical_name=v.get('physical_name')) for k,v in old.get('pending_entities',{}).items()},chat_entities=['incident'])
(out/'baseline-scope.json').write_text(json.dumps(base,ensure_ascii=False,indent=2),encoding='utf-8')
# Existing formal entrypoint is only inspected; it is not invoked because it would
# send unmetered permission SQL before rejecting a changed catalog pin.
protected=['backend/app/sql_agent/owner_runtime.py','backend/app/sql_agent/catalog.py','backend/app/sql_agent/validator.py','backend/app/sql/client.py','backend/app/core/auth.py','backend/app/sql_agent/owner_provider.py','backend/app/sql_agent/readonly_policy.py','backend/app/schema_catalog.json','start_local.bat']
checks={p:subprocess.run(['git','diff','--quiet','6d8af70','--',p],cwd=root).returncode==0 for p in protected}
(out/'protected-core.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
print('PROTECTED_CORE_UNCHANGED',all(checks.values()))
