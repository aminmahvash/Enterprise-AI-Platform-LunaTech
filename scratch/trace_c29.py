import sys
sys.stdout.reconfigure(encoding='utf-8')
import test_golden_offline as tgo

with tgo._offline_stubs():
    svc = tgo.build_chat_service()
    sid = 'chat_29_a'
    res1 = svc.ask('تعداد تیکت‌های نیرو فراب پاسارگاد', session_id=sid)
    print('Turn 1 answer:', res1.answer)
    print('Turn 1 meta:', res1.meta)
    
    ctx = svc._sessions.get_conversation_context(sid)
    print('Session context customer:', ctx.get('customer'), 'last_count:', ctx.get('last_count'))
    
    res2 = svc.ask('لیست کن', session_id=sid)
    print('Turn 2 answer:', res2.answer)
    print('Turn 2 meta:', res2.meta)
