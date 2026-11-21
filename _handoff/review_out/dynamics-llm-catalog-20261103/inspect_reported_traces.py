"""Existing trace evidence only; no SQL or provider call, no content export."""
import sys,json,logging
from pathlib import Path
ROOT=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech');sys.path.insert(0,str(ROOT/'backend'));logging.disable(logging.CRITICAL)
from app.sql_agent.owner_runtime import config_path
ids=('18205cba9300','8b824a060260','711286bb3391','8954d1a3d8ae','c4c0cd229caa','008125b38749')
fields=('utc','trace_id','build_id','event','stage','status','code','reason','route','route_initial','route_final','policy','provider','model','native_sql_attempts','external_model_attempts','query_executed','status_code','source_type','response_source')
records={k:[] for k in ids}
for path in (config_path().parent/'trace-18001').glob('owner-trace*.jsonl'):
 for line in path.read_text(encoding='utf-8').splitlines():
  try:v=json.loads(line)
  except ValueError:continue
  if v.get('trace_id') in records:records[v['trace_id']].append({k:v[k] for k in fields if k in v})
out=Path(__file__).parent/'reported-traces.json';out.write_text(json.dumps(records,indent=2),encoding='utf-8')
print(json.dumps({k:dict(events=len(v),finished=[x for x in v if x.get('event')=='request_finished'],model_responses=[x for x in v if x.get('event')=='provider_transport_completed']) for k,v in records.items()}))
