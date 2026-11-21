import json
from pathlib import Path
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
path=root/'docs/artifacts/sql-agent-stage2-20261101/scope-comparison.json'
data=json.loads(path.read_text(encoding='utf-8'))
sources={k:v for k,v in data['baseline']['sources'].items() if k!='activitypointer'}
target=root/'backend/app/sql_agent/owner_scope_baseline.v1.json'
with target.open('w',encoding='utf-8',newline='\n') as f:
    json.dump(dict(baseline='36c7c20',sources=sources,relationships=data['baseline']['relationships']),f,indent=2)
    f.write('\n')
with path.open('w',encoding='utf-8',newline='\n') as f:
    json.dump(data,f,indent=2);f.write('\n')
print('WROTE_TECHNICAL_SCOPE_ONLY',len(sources))
