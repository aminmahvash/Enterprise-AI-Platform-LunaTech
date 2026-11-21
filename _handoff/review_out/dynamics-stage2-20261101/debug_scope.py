from test_stage2_owner_tools import OwnerTools,NAME
x=OwnerTools('test_case28_states_scope_sort_and_second_normal_sse');x.setUp()
try:
 r=x.request('تیکتهای شرکت «'+NAME+'»');ctx=x.service.session_store.get_conversation_context(r['session_id'])
 print('META',r['meta']);print('SQL_SCOPE',(ctx.get('dialogue_v1') or {}).get('sql'));print('CALL_SHAPES',[(sql,len(p)) for sql,p in x.calls])
 print('FOLLOWUP_PLAN',x.service.session_store.preview_owner_turn('فقط بازها',r['session_id']))
finally:x.doCleanups()
