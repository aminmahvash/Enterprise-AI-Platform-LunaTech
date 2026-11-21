"""Opt-in, bounded probes of the existing local API; never persist CRM rows."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from threading import Timer
import os
from uuid import uuid4


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-live', action='store_true', required=True)
    parser.add_argument('--stream', action='store_true')
    parser.add_argument('--compare-reference', action='store_true')
    parser.add_argument('--only-prefix', action='store_true')
    args = parser.parse_args()
    sys.path[:0] = [str(Path(__file__).resolve().parent),
                   str(Path(__file__).resolve().parent / '.venv/Lib/site-packages')]
    import httpx
    from app.services.question_router import _norm
    with httpx.Client(base_url='http://127.0.0.1:5173', trust_env=False,
                      timeout=httpx.Timeout(120, connect=3)) as client:
        build = client.get('/api/local-pilot').json().get('build_id')

        def ask(question, session=None, label='fresh'):
            rid = str(uuid4())
            payload = {'question':question, 'model':'qwen2.5:7b', 'provider_mode':'local',
                       'date_filter':'all', 'request_id':rid, 'max_tokens':128}
            if session: payload['session_id'] = session
            timer = Timer(135, lambda: os._exit(124))
            timer.daemon = True
            timer.start()
            try:
                response = client.post('/api/chat/stream' if args.stream else '/api/chat',
                    json=payload, headers={'Origin':'http://127.0.0.1:5173'})
            finally:
                timer.cancel()
            if response.status_code != 200:
                print(json.dumps({'request_id':rid,'question':question,'http':response.status_code}), flush=True)
                return None
            if args.stream:
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                result = next((e for e in events if e.get('type')=='meta'), {})
                answer = ''.join(e.get('content','') for e in events if e.get('type')=='token')
                terminal = events[-1] if events else {}
            else:
                result, terminal = response.json(), {'type':'response'}
                answer = result.get('answer','')
            meta, table = result.get('meta') or {}, result.get('table') or {}
            rows = table.get('rows') or []
            comparison = None
            if args.compare_reference and 'شروع' in question and meta.get('status')=='done':
                import sqlglot
                from sqlglot import exp
                from app.core.config import get_settings
                from app.sql.client import SqlAgentReadOnlyClient
                from app.sql_agent.catalog import get_active_sources
                from app.sql_agent.validator import validate_and_bound
                tree = sqlglot.parse_one(meta['generated_sql'],read='tsql')
                likes = list(tree.find_all(exp.Like))
                limit = int(tree.args['limit'].expression.this)
                snapshot = get_active_sources()
                sql = "SELECT COUNT(*) AS n FROM dbo.OpportunityBase WHERE StatusCode IN (1,2) AND Name LIKE N'پ%'"
                bounded = validate_and_bound(sql,snapshot=snapshot,max_rows=20,max_length=4000)
                reference = SqlAgentReadOnlyClient(get_settings()).exec_readonly(bounded,max_rows=1,timeout=15)['rows'][0]['n']
                comparison = {'reference_count':reference,'same_bounded_count':len(rows)==min(reference,limit),
                    'all_returned_names_match':all(str(row.get('Name','')).startswith('پ') for row in rows),
                    'unicode_literal_preserved':any(isinstance(n.expression,exp.National) and n.expression.this=='پ%' for n in likes),
                    'same_readonly_account':True}
            # SQL literals may contain record IDs; never persist those values.
            sql = meta.get('generated_sql','')
            sql = re.sub(r"N?'(?:''|[^'])*'", "'<redacted>'", sql)
            print(json.dumps({'request_id':rid,'session_hash':digest(result.get('session_id')),
                'context_case':label,'question':question,'normalized':_norm(question),
                'transport':'SSE' if args.stream else 'normal','runtime_build':build,
                'route':meta.get('route'),'template_id':meta.get('template_id'),
                'intent':meta.get('intent'),'kind':result.get('kind'),'status':meta.get('status'),
                'query_executed':meta.get('query_executed'),'sql_redacted':sql,
                'declared_rows':meta.get('row_count'),'response_rows':len(rows),
                'answer_type':meta.get('answer_type'),'response_row_count':meta.get('response_row_count'),
                'reference_comparison':comparison,
                'response_columns':table.get('columns'),'answer_hash':digest(answer),
                'answer_mentions_no_support':'تأیید نشده' in answer or 'پشتیبانی' in answer,
                'reference':{k:meta[k] for k in ('reference_entity','reference_request_id','reference_hash','reason') if k in meta},
                'terminal':terminal.get('type'),'terminal_status':terminal.get('status'),
                'ids_match':meta.get('request_id')==rid}, ensure_ascii=True), flush=True)
            return result.get('session_id')

        if not args.only_prefix:
            for question in ('اینسیدنت چیه','جدول اینسیدنت چیه','جوابش چی داده شده؟'):
                ask(question)
            session = ask('آخرین تیکت', label='reference_origin')
            ask('جوابش چی داده شده؟', session, 'same_session')
        ask('فرصت‌های باز که نامشان با پ شروع می‌شود')
        if not args.only_prefix: ask('تعداد تیکت‌های این هفته')


if __name__ == '__main__': main()
