"""Read already registered owner choices; no model discovery/generation or SQL."""
import sys,json,logging
from pathlib import Path
from datetime import datetime,timezone
OUT=Path(__file__).parent;sys.path.insert(0,str(OUT/'worktree/backend'));logging.disable(logging.CRITICAL)
import httpx
from app.sql_agent.owner_local_control import control
from app.sql_agent import owner_runtime as r,owner_enrollment as e
from app.sql_agent.trace import safe_provider_diagnostic
e.check_continuous(r.load_config());before=control(18004);assert before and before['ready']
with httpx.Client(base_url='http://127.0.0.1:18004',headers={'Origin':'http://127.0.0.1:18004'},trust_env=False,timeout=5) as client:
 login=control(18004,'bootstrap');assert client.post('/api/local-owner/bootstrap',json=login).status_code==200;login.clear()
 response=client.get('/api/llm/connection/profiles');assert response.status_code==200;choices=response.json();assert choices['consent_given'] is True
after=control(18004);assert before['native_sql_attempts']==after['native_sql_attempts'] and before['provider_attempts']==after['provider_attempts']
diagnostics=[]
for line in (r.config_path().parent/'metrics.jsonl').read_text(encoding='utf-8').splitlines()[-100:]:
 try:safe=safe_provider_diagnostic(json.loads(line).get('provider_diagnostic'))
 except ValueError:continue
 if safe:diagnostics.append(safe)
doc=dict(utc=datetime.now(timezone.utc).isoformat(),profiles=[{k:p[k] for k in ('provider','model','enabled','is_active','key_present')} for p in choices['profiles']],sql_sent=0,provider_calls=0,diagnostics=diagnostics[-1:])
(OUT/'registered-profiles-and-limit.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(doc))
