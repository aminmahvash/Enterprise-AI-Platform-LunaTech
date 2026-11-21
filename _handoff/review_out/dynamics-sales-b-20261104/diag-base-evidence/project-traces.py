import json
from pathlib import Path
from datetime import datetime
from collections import defaultdict
import re

out=Path(__file__).resolve().parent
prev=out.parent/'merge-ui-continuation'
state=json.loads((out.parent/'isolated-state.json').read_text(encoding='utf-8-sig'))
def load(name):
    return json.loads((prev/name).read_text(encoding='utf-8-sig'))
early=load('ui-request-correlation.json')
ui=load('smoke-ui.json')
for row in ui:
    if not row.get('requestId'):
        row['requestId']=early[row['id']]
ordered=[ui[0]['requestId'],load('smoke-api-count.json')[0]['request_id']]
ordered += [row['requestId'] for row in ui[1:] if row['id']!='12']
ordered += [row['request_id'] for row in load('smoke-api-middle.json')]
ordered += [next(row['requestId'] for row in ui if row['id']=='12')]
ordered += [row['request_id'] for row in load('smoke-api-end.json')]
events=defaultdict(list)
requests={}
for file in (Path(state['path'])/'trace-18004').glob('owner-trace*.jsonl'):
    with file.open(encoding='utf-8-sig') as handle:
        for line in handle:
            try:
                event=json.loads(line)
            except ValueError:
                continue
            if event.get('build_id')!='3c69bd584f1fe244':continue
            tid=event.get('trace_id')
            if not tid:continue
            events[tid].append(event)
            if event.get('event')=='request_received':requests[tid]=event['utc']
pairs=sorted(requests.items(),key=lambda item:item[1])
assert len(pairs)>=len(ordered)
lookup=dict(zip(ordered,[tid for tid,_ in pairs]))
for row in ui:
    assert lookup[row['requestId']]==row['trace'], (row['id'],lookup[row['requestId']],row['trace'])
safe_fields='utc event stage status reason code error_type route entity operation contract_field reference_kind requested_field date_period clarification role source_type response_source policy http_status sqlstate native_error native_code driver_error_category provider model elapsed_ms row_count attempt remaining_ms'.split()
target=['bffc5f0a','0d9d3f2e','ecc6191f','d2ead199','84171d14']
data={}
for prefix in target:
    rid=next(r for r in ordered if r.startswith(prefix))
    tid=lookup[rid]
    rows=[]
    for raw in sorted(events[tid],key=lambda row:row['utc']):
        row={key:raw[key] for key in safe_fields if key in raw and (raw[key] is None or isinstance(raw[key],(int,float,bool)) or re.fullmatch(r'[A-Za-z0-9_:@.+()/ -]{1,130}',str(raw[key])))}
        row['known_fields']=sorted(set(raw)-set(row)-{'sql_template','question','answer','payload','content','record','notes'})
        rows.append(row)
    data[prefix]=dict(request_id=rid,trace_id=tid,events=rows)
(out/'trace-projection.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
for key,value in data.items():
    print(key,value['trace_id'])
    for row in value['events']:
        if row['event'] in ('request_received','request_finished','request_failed','native_sql_send') or any(x in row['event'] for x in ('fail','provider','semantic','proposal','sql','response_contract')):
            print(json.dumps({k:v for k,v in row.items() if k!='known_fields'},ensure_ascii=True))
