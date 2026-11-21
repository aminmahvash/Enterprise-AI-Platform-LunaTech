"""Reviewed offline only: same owner test fixture, no real SQL/provider/config."""
import json
import os
from pathlib import Path
from test_stage2_owner_tools import OwnerTools

records=[]
for streaming in (False,True):
    case=OwnerTools('test_case28_states_scope_sort_and_second_normal_sse')
    case.setUp()
    try:
        sid=None
        questions=['تعداد تیکتهای شرکت «CUSTOMER_SCOPE_SENTINEL»','لیست کن','فقط بازها',
                   'براساس اولویت مرتب کن','ردیف دوم را توضیح بده','آخرین یادداشتش چیست؟']
        for question in questions:
            before=len(case.calls)
            result=case.request(question,streaming,sid)
            case.assertEqual(result['meta']['status'],'done',result['meta'])
            sid=result['session_id']
            context=case.service.session_store.get_conversation_context(sid)['dialogue_v1']
            records.append(dict(mode='SSE_inprocess' if streaming else 'Normal_inprocess',
                question='customer_count' if 'CUSTOMER_SCOPE_SENTINEL' in question else question,
                status=result['meta']['status'],
                result_rows=len((result.get('table') or {}).get('rows',[])),
                execution_boundary_calls=len(case.calls)-before,
                queries=[dict(sql=sql,params=[{'type':type(p).__name__,'value':'MASKED'} for p in params])
                         for sql,params in case.calls[before:]],
                reference_rows=len((context.get('row_reference') or {}).get('row_ids',[])),
                current_index=(context.get('current_record') or {}).get('index'),
                validation='accepted_by_real_snapshot_and_validator'))
    finally:
        case.doCleanups()
Path(os.environ['TEMP'],'synthetic-turn-evidence.json').write_text(
    json.dumps(dict(evidence='SYNTHETIC_IO_NOT_LIVE_SQL',turns=records),ensure_ascii=False,indent=2),encoding='utf-8')
print('SYNTHETIC_TURN_EVIDENCE',len(records))
