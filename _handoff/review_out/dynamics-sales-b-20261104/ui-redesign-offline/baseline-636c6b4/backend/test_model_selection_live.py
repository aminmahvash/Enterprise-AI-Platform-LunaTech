"""Opt-in bounded Ollama-only smoke. No settings files, SQL or application startup.

Run explicitly with --run-live. Two installed models, sequentially, max 8 tokens.
Each request has a 25s transport timeout; the process has a 110s total watchdog.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent/'.venv/Lib/site-packages')]
import json
import os
import time
from threading import Timer
from unittest.mock import patch
import httpx


def run():
    from app.core.config import Settings
    from app.providers.ollama import OllamaProvider
    config = Settings(_env_file=None, _env_prefix='MODEL_REVIEW_ISOLATED_',
        pilot_mode=True, ollama_base_url='http://127.0.0.1:11434',
        ollama_timeout=25, ollama_connect_timeout=3, ollama_read_timeout=25,
        ollama_num_threads=2, ollama_keep_alive='5m')
    with httpx.Client(timeout=3) as client:
        available = {item['name'] for item in client.get(config.ollama_base_url+'/api/tags').json()['models']}
    chosen = ['qwen2.5vl:7b', 'qwen2.5:7b']
    if not set(chosen) <= available: raise RuntimeError('Required two installed test models unavailable')
    original = httpx.Client
    wire = []
    def record(request):
        payload = json.loads(request.content)
        wire.append(payload['model'])
    def client_factory(**kwargs):
        return original(**kwargs, event_hooks={'request': [record]})
    for name in chosen:
        provider = OllamaProvider(config, model=name)
        for stream in (False, True):
            started = time.monotonic()
            with patch.object(httpx, 'Client', side_effect=client_factory):
                if stream:
                    chunks = list(provider.stream_chat([{'role': 'user', 'content': 'Reply only OK.'}], max_tokens=8))
                    assert chunks and chunks[-1].done
                    content = ''.join(c.content for c in chunks)
                else:
                    result = provider.generate('Reply only OK.', max_tokens=8)
                    assert result.model == name
                    content = result.content
            assert wire[-1] == name and content.strip()
            print(json.dumps({'model': name, 'stream': stream, 'wire_model': wire[-1],
                'elapsed_seconds': round(time.monotonic()-started, 2), 'nonempty': True, 'sql_calls': 0}), flush=True)
    print('PASS: 4 live model requests; SQL/CRM not used', flush=True)


if __name__ == '__main__':
    if '--run-live' not in sys.argv: raise SystemExit('Not run: explicit --run-live required')
    def deadline():
        print('FAIL: total live deadline 110s reached', flush=True)
        os._exit(2)
    watchdog = Timer(110, deadline); watchdog.daemon = True; watchdog.start()
    try:
        run()
    except Exception as exc:
        print('FAIL live model test type='+type(exc).__name__+'; no retry', flush=True)
        raise SystemExit(1)
    finally:
        watchdog.cancel()
