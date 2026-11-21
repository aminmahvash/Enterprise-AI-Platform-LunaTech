import json, sys
sys.stdout.reconfigure(encoding='utf-8')
trace_file = r'C:\Users\Administrator\AppData\Local\LunaTech\sql-agent-sales-b-18004\trace-18004\owner-trace.jsonl'
lines = open(trace_file, encoding='utf-8').readlines()
traces = {}
for line in lines:
    ev = json.loads(line)
    tid = ev.get('trace_id')
    if tid:
        traces.setdefault(tid, []).append(ev)

for tid, evs in traces.items():
    if evs[0].get('utc', '') > '2026-11-07T09:25:00':
        q_temp = next((e.get('question_template') for e in evs if e.get('event') == 'request_started'), '')
        ans = ''.join([e.get('content', '') for e in evs if e.get('event') == 'token']).strip()[:60]
        models = [(e.get('stage'), e.get('provider'), e.get('model')) for e in evs if e.get('event') == 'provider_chain_attempt']
        route = next((e.get('route') for e in evs if e.get('event') == 'agent_proposal'), '')
        mode = next((e.get('reason') for e in evs if e.get('event') == 'agent_proposal'), '')
        print(f"Trace: {tid} | Time: {evs[0].get('utc')[11:19]} | Route: {route}/{mode}")
        print(f"  Q: {q_temp}")
        print(f"  Models: {models}")
        print(f"  Ans: {ans}")
        print('-'*50)
