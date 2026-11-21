"""Explicit, bounded local endpoint probes. No settings imports or secret output.

Business rows/answers are never written; only structural response evidence.
Run only with the owner's approval for the local reader's existing catalog scope.
"""
import argparse
import json
import sys
import time
import os
from threading import Timer
from pathlib import Path
from uuid import uuid4

QUESTIONS = ['فرصت هاب باز', 'فرصت‌های باز', 'فرصت های باز', 'فرصت‌ها باز', 'تیکت‌های باز',
             'سلام', 'چه کارهایی می‌تونی بکنی؟', 'آخرین تیکت', 'تعداد تیکت‌های این هفته',
             'این هفته چند تیکت ثبت شده؟', 'نام و شماره حساب مشتریان را نشان بده',
             'نام اشخاص را با شماره تلفن فهرست کن', 'سرنخ‌ها را به تفکیک وضعیت بشمار',
             'آخرین تیکت با اولویت بالا', 'فرصت‌های باز که نامشان با پ شروع می‌شود',
             'تیکت‌ها را در این مدت فهرست کن']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-live', action='store_true', required=True)
    parser.add_argument('--indices', default='0')
    parser.add_argument('--stream', action='store_true')
    parser.add_argument('--compare-reference', action='store_true')
    args = parser.parse_args()
    sys.path[:0] = [str(Path(__file__).resolve().parent),
                   str(Path(__file__).resolve().parent / '.venv/Lib/site-packages')]
    import httpx
    def deadline(rid):
        if args.stream:
            try:
                httpx.post('http://127.0.0.1:5173/api/chat/stream/'+rid+'/cancel',
                           headers={'Origin':'http://127.0.0.1:5173'}, timeout=3, trust_env=False)
            except Exception: pass
        print('LIVE_DEADLINE_EXCEEDED request_id='+rid, flush=True)
        os._exit(124)
    with httpx.Client(base_url='http://127.0.0.1:5173', trust_env=False,
                      timeout=httpx.Timeout(120, connect=3)) as client:
        build = client.get('/api/local-pilot').json().get('build_id')
        for index in map(int, args.indices.split(',')):
            question, rid = QUESTIONS[index], str(uuid4())
            payload = {'question': question, 'provider_mode': 'local', 'model': 'qwen2.5:7b',
                       'request_id': rid, 'date_filter': 'all', 'max_tokens': 96}
            started = time.monotonic()
            timer = Timer(135, deadline, args=(rid,))
            timer.daemon = True
            timer.start()
            response = client.post('/api/chat/stream' if args.stream else '/api/chat', json=payload,
                                   headers={'Origin': 'http://127.0.0.1:5173'})
            timer.cancel()
            if response.status_code != 200:
                print(json.dumps({'question': question, 'request_id': rid, 'http': response.status_code}), flush=True)
                continue
            if args.stream:
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                result = next((e for e in events if e['type'] == 'meta'), {})
                terminal = events[-1]['type'] if events else 'missing'
                answer = ''.join(e.get('content','') for e in events if e['type']=='token')
                ids_match = all(e.get('request_id')==rid for e in events if e['type'] in ('token','done','error'))
            else:
                result, terminal = response.json(), 'response'
                answer, ids_match = result.get('answer',''), result.get('request_id')==rid
            table = result.get('table') or {}
            rows = table.get('rows') or []
            # Only a single numeric scalar is eligible for evidence output.
            scalar = list(rows[0].values())[0] if len(rows) == 1 and len(rows[0]) == 1 else None
            if type(scalar) not in (int, float): scalar = None
            reference = None
            if args.compare_reference and index in (1,2,3,7) and result.get('meta',{}).get('status')=='done':
                from app.core.config import get_settings
                from app.sql.client import SqlAgentReadOnlyClient
                from app.sql_agent.catalog import get_active_sources
                from app.sql_agent.validator import validate_and_bound
                snapshot = get_active_sources()
                reader = SqlAgentReadOnlyClient(get_settings())
                opportunity = index in (1,2,3)
                sql = ('SELECT TOP 10 OpportunityId, StatusCode FROM dbo.OpportunityBase '
                       'WHERE StatusCode IN (1,2) ORDER BY CreatedOn DESC, OpportunityId DESC' if opportunity else
                       'SELECT TOP 1 TicketNumber FROM dbo.Incident ORDER BY CreatedOn DESC, TicketNumber DESC')
                bounded = validate_and_bound(sql, snapshot=snapshot, max_rows=10, max_length=4000)
                observed = reader.exec_readonly(bounded, max_rows=10, timeout=15)['rows']
                reference = {'same_ordered_ids': [str(r['opportunity_id' if opportunity else 'ticket']).lower() for r in rows] ==
                             [str(r['OpportunityId' if opportunity else 'TicketNumber']).lower() for r in observed],
                             'reference_rows':len(observed), 'reader':'dedicated_readonly', 'timeout_seconds':15}
                if opportunity:
                    reference['same_status_codes'] = [r['status_code'] for r in rows] == [r['StatusCode'] for r in observed]
            print(json.dumps({'question': question, 'request_id': rid, 'http': response.status_code,
                              'elapsed_s': round(time.monotonic()-started, 2), 'terminal': terminal,
                              'kind': result.get('kind'), 'meta': result.get('meta'),
                              'runtime_build':build, 'request_ids_match':ids_match,
                              'grouped_rows_rendered': all('| '+' | '.join(str(r.get(c)) for c in table['columns'])+' |' in answer for r in rows)
                                  if result.get('meta',{}).get('answer_type')=='count' and len(rows)>1 else None,
                              'columns': table.get('columns'), 'rows_received': len(rows),
                              'scalar': scalar, 'scalar_answer': result.get('answer') if scalar is not None else None,
                              'reference':reference}, ensure_ascii=True), flush=True)


if __name__ == '__main__': main()
