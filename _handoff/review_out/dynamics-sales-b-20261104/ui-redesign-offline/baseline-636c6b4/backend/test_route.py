import sys
sys.path.insert(0, '.')
from app.services.question_router import get_question_router, QuestionRoute

router = get_question_router()

test_cases = [
    'مدیران صنعت چند تیکت داره؟',
    'مدیران صنعت چند تیکت دارد؟',
    'مدیران صنعت چند تیکت دارد',
    'نیرو فراب چند تیکت دارد',
    'مدیران صنیعت چند تیکت دارد؟',
    'تعداد تیکت نیرو فراب',
    'رضایی چند تیکت دارد؟',
    'چند تیکت داریم؟',
    'تعداد تیکت های شیخی',
    'مقایسه نیرو فراب و مدیران صنعت',
]

with open('route_output.txt', 'w', encoding='utf-8') as f:
    for tc in test_cases:
        decision = router.classify(tc)
        f.write(f'{repr(tc)} -> route={decision.route}, conf={decision.confidence}, reason={decision.reason}, params={decision.params}\n')