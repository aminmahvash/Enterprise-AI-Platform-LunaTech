import sys
sys.stdout.reconfigure(encoding='utf-8')
import test_golden_offline as tgo

with tgo._offline_stubs():
    svc = tgo.build_chat_service()
    res1 = svc.ask('آخرین تیکت نیرو فراب پاسارگاد', session_id='test_c28')
    print('Turn 1 answer:', res1.answer[:50])
    res2 = svc.ask('فقط بازها', session_id='test_c28')
    print('Turn 2 res.route:', getattr(res2, 'route', None))
    print('Turn 2 res.answer:', res2.answer)
    print('Turn 2 res.meta:', res2.meta)
