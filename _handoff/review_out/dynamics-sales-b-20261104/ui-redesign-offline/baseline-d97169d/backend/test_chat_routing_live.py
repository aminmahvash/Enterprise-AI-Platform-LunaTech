"""Opt-in, bounded live checks of two non-data questions through local Vite.

No application/settings imports, .env access, SQL client or CRM data question.
The same payload shape as the panel is sent to the real ordinary/SSE endpoints.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from threading import Timer
import time
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-live', action='store_true')
    args = parser.parse_args()
    if not args.run_live:
        parser.error('Explicit --run-live required; sends only greeting and capabilities.')
    sys.path.insert(0, str(Path(__file__).resolve().parent / '.venv/Lib/site-packages'))
    import httpx

    def deadline():
        print('TOTAL_DEADLINE_EXCEEDED 110s', flush=True)
        os._exit(124)
    timer = Timer(110, deadline)
    timer.daemon = True
    timer.start()
    try:
        with httpx.Client(base_url='http://127.0.0.1:5173', trust_env=False,
                          timeout=httpx.Timeout(40, connect=3)) as client:
            for stream in (False, True):
                for question in ('سلام', 'چه کارهایی می‌تونی بکنی؟'):
                    request_id = str(uuid4())
                    payload = {'question': question, 'provider_mode': 'local', 'model': 'qwen2.5:7b',
                               'date_filter': 'all', 'max_tokens': 96, 'request_id': request_id}
                    started = time.monotonic()
                    response = client.post('/api/chat/stream' if stream else '/api/chat', json=payload,
                                           headers={'Origin': 'http://127.0.0.1:5173'})
                    if response.status_code != 200:
                        raise RuntimeError('HTTP_STATUS_' + str(response.status_code))
                    if stream:
                        events = [json.loads(line[6:]) for line in response.text.splitlines()
                                  if line.startswith('data: ')]
                        assert events[-1]['type'] == 'done', 'No successful terminal event'
                        assert sum(e['type'] == 'done' for e in events) == 1
                        assert not any(e['type'] == 'error' for e in events)
                        assert events[-1]['status'] == 'done'
                        result = next(e for e in events if e['type'] == 'meta')
                        answer = ''.join(e['content'] for e in events if e['type'] == 'token')
                    else:
                        result = response.json()
                        answer = result['answer']
                    assert result['kind'] == 'general'
                    assert result['meta']['route'] == 'GENERAL'
                    assert result['meta']['query_executed'] is False
                    assert result['meta']['source_type'] == 'general'
                    assert answer.strip() and 'پاسخ معتبر از SQL Agent' not in answer
                    assert result['provider'] == 'system' and result['model'] == 'catalog'
                    assert result['meta']['requested_model'] == payload['model']
                    print(json.dumps({'question': question, 'stream': stream, 'request_id': request_id,
                                      'route': result['meta']['route'], 'provider': result['provider'],
                                      'model': result['model'], 'query_executed': False,
                                      'elapsed_s': round(time.monotonic() - started, 2),
                                      'answer': answer}, ensure_ascii=True), flush=True)
        print('LIVE_GENERAL_CHECKS=4 PASS; browser not verified; no CRM data query requested', flush=True)
    finally:
        timer.cancel()


if __name__ == '__main__':
    main()
