"""Explicit local endpoint probe; stores diagnostics, never CRM field values."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-live', action='store_true', required=True)
    parser.add_argument('--phase', choices=('before', 'after', 'reference', 'customer-sequence'), required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / 'backend/.venv/Lib/site-packages'))
    import httpx
    records = []
    with httpx.Client(base_url='http://127.0.0.1:5173', trust_env=False,
                      timeout=httpx.Timeout(55, connect=3)) as client:
        build = client.get('/api/local-pilot').json().get('build_id')
        if args.phase=='reference':
            # Only the existing restricted account, approved projection and
            # independent bounded SELECT; no customer relationship is enabled.
            sys.path.insert(0,str(root/'backend'))
            import logging
            logging.disable(logging.CRITICAL)
            from app.core.config import get_settings
            from app.sql.client import SqlAgentReadOnlyClient
            from app.sql_agent.catalog import get_active_sources
            from app.sql_agent.validator import validate_and_bound
            rid = str(uuid4())
            payload = dict(question='آخرین تیکت',request_id=rid,provider_mode='local',
                           model='qwen2.5:7b',date_filter='all')
            response = client.post('/api/chat',json=payload,headers={'Origin':'http://127.0.0.1:5173'})
            response.raise_for_status()
            first = response.json()
            if first['meta']['status']!='done': raise RuntimeError('No successful reference origin')
            record_id = first['table']['rows'][0]['incident_id']
            readonly = SqlAgentReadOnlyClient(get_settings())
            snapshot = get_active_sources()
            def read(sql,params=()):
                bounded = validate_and_bound(sql,snapshot=snapshot,max_rows=1,max_length=4000)
                return readonly.exec_readonly(bounded,params,max_rows=1,timeout=15)['rows']
            latest = read('SELECT TOP 1 IncidentId FROM dbo.Incident ORDER BY CreatedOn DESC, TicketNumber DESC')
            payload.update(question='وضعیتش چیست؟',session_id=first['session_id'],request_id=str(uuid4()))
            response = client.post('/api/chat',json=payload,headers={'Origin':'http://127.0.0.1:5173'})
            response.raise_for_status()
            status = response.json()
            if status['meta']['status']!='done': raise RuntimeError('No successful status read')
            actual = status['table']['rows'][0]
            expected = read('SELECT TOP 1 StateCode, StatusCode FROM dbo.Incident WHERE IncidentId = ?',[record_id])
            records.append(dict(build=build,latest_request_id=rid,status_request_id=payload['request_id'],
                same_readonly_account=True,reference_timeout_seconds=15,
                latest_id_matches=bool(latest) and str(latest[0]['IncidentId']).lower()==str(record_id).lower(),
                state_status_match=bool(expected) and all(actual.get(k)==expected[0].get(k) for k in ('StateCode','StatusCode')),
                snapshot_guaranteed=False))
            print(json.dumps(records[-1]),flush=True)
        for stream in (() if args.phase=='reference' else (False, True)):
            session = None
            questions = ('آخرین تیکت ساتین','توضیح بده','مدیرش چه کسی بوده','وضعیتش چیست؟') if args.phase=='customer-sequence' else (
                             'سلام', 'خوبی؟', 'آخرین تیکت آقای نظری چی بوده',
                             'آخرین تیکت ساتین', 'آخرین تیکت', 'توضیح بده',
                             'مدیرش چه کسی بوده', 'وضعیتش چیست؟')
            for question in questions:
                rid = str(uuid4())
                payload = dict(question=question, request_id=rid, provider_mode='local',
                               model='qwen2.5:7b', date_filter='all', max_tokens=128)
                if session: payload['session_id'] = session
                try:
                    response = client.post('/api/chat/stream' if stream else '/api/chat',
                        json=payload, headers={'Origin':'http://127.0.0.1:5173'})
                    response.raise_for_status()
                    if stream:
                        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
                        result = next(e for e in events if e.get('type')=='meta')
                        terminal = events[-1].get('type')
                    else:
                        result, terminal = response.json(), 'response'
                    session = result['session_id']
                    meta = result.get('meta') or {}
                    records.append(dict(request_id=rid, question=question, stream=stream,
                        session_hash=hashlib.sha256(session.encode()).hexdigest()[:16],
                        build=build, kind=result['kind'], provider=result.get('provider'), terminal=terminal,
                        rows=len((result.get('table') or {}).get('rows') or []),
                        meta={k:meta.get(k) for k in ('route','template_id','reason','status','intent',
                            'query_executed','reference_entity','reference_hash','reference_request_id',
                            'response_source','llm_calls','data_reads','row_count')}))
                except (httpx.HTTPError, ValueError, KeyError, StopIteration) as exc:
                    records.append(dict(request_id=rid, question=question, stream=stream,
                                        error=type(exc).__name__))
                    break  # No retry after a failed/expired request.
                print(json.dumps(records[-1], ensure_ascii=True), flush=True)
    out = root / 'data/review_backups/crm-context-20261020' / (args.phase+'-'+str(build)[:12]+'-live.json')
    if out.exists(): raise RuntimeError('Evidence already exists; refusing overwrite')
    out.write_text(json.dumps(records, indent=2, ensure_ascii=True), encoding='utf-8')
    print('EVIDENCE='+str(out))
    return int(any('error' in r for r in records))


if __name__ == '__main__': raise SystemExit(main())
