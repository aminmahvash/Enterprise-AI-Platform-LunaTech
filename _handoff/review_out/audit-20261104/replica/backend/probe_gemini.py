"""Explicit fixed-text Gemini probe; shared CLI/web ledger, no CRM inputs."""
import argparse
import json
import logging
import os
from pathlib import Path
import sys
import time


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-live',action='store_true',required=True)
    parser.add_argument('--resume-live',action='store_true',help='Authorize one new attempt in the existing mission ledger.')
    args=parser.parse_args()
    if not args.resume_live:
        print('BLOCKED: existing mission ledger; no automatic rerun')
        return 2
    root=Path(__file__).resolve().parent.parent
    sys.path[:0]=[str(root/'backend'),str(root/'backend/.venv/Lib/site-packages')]
    logging.disable(logging.CRITICAL)
    os.environ.update(GEMINI_EXPERIMENTAL_ENABLED='true',GEMINI_SYNTHETIC_FIXTURE='true',ENVIRONMENT='development')
    from app.core.config import get_settings
    from app.providers.gemini import GeminiProvider
    from app.providers.gemini_egress import recorded_budget,synthetic_scope,SYNTHETIC_PROBE_TEXT
    from app.providers.base import ModelServiceError
    settings=get_settings()
    out=root/'data/review_backups/gemini-20261020'
    result={'key':'present' if settings.gemini_api_key else 'absent','api':'generateContent','deadline_seconds':25}
    try:
        with recorded_budget(out/'external-budget.json') as budget:
            evidence=out/f'probe-resume-{budget.used+1}.json'
            if evidence.exists():
                print('BLOCKED: evidence exists; it will not be overwritten')
                return 2
            try:
                provider=GeminiProvider(settings)
                result['model']=provider.model
                started=time.perf_counter()
                with synthetic_scope(settings,(SYNTHETIC_PROBE_TEXT,),budget=budget,
                        deadline=time.monotonic()+25,request_id='synthetic-probe'):
                    response=provider.generate(SYNTHETIC_PROBE_TEXT,max_tokens=64,stage='probe')
                valid=response.content.strip()=='OK'
                result['probe']={'status':'success' if valid else 'wrong_content',
                    'latency_ms':int((time.perf_counter()-started)*1000),'content_matches':valid,
                    'response':response.content if valid else None,'usage':response.usage}
            except ModelServiceError as exc:
                result['probe']={'status':'failed','code':exc.code,'public_status':exc.status_code,'message':str(exc)}
            result['external_requests_used']=budget.used
            evidence.write_text(json.dumps(result,indent=2),encoding='utf-8')
    except ModelServiceError as exc:
        result['probe']={'status':'failed','code':exc.code,'public_status':exc.status_code,'message':str(exc)}
    print(json.dumps(result))
    return 0 if result.get('probe',{}).get('status')=='success' else 2


if __name__=='__main__': raise SystemExit(main())
