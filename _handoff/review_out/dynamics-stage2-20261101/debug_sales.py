from test_stage2_owner_tools import OwnerTools
x=OwnerTools('test_note_uses_the_current_sales_entity_type');x.setUp()
try:
 r=x.request('فرصتها را لیست کن');sid=r['session_id']
 print('LIST_META',r['meta']);print('SCOPE',x.service.session_store.get_conversation_context(sid)['dialogue_v1'])
 record=x.request('اولی را توضیح بده',False,sid)
 print('DETAIL_META',record['meta']);print('AGENT_WIRE',x.post.call_args.args[2]['messages'][-1]['content'])
finally:x.doCleanups()
