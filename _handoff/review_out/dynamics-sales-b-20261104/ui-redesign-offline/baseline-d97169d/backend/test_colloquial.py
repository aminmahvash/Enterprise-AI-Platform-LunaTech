import sys
sys.path.insert(0, '.')
from app.services.question_router import get_question_router

router = get_question_router()

# Test colloquial patterns
test_cases = [
    'رضایی چندتاست',
    'نیرو فراب چندتاست',
    'مدیران صنعت چندتاست',
]

with open('colloquial_route.txt', 'w', encoding='utf-8') as f:
    for tc in test_cases:
        decision = router.classify(tc)
        f.write(f'{repr(tc)} -> route={decision.route}, reason={decision.reason}\n')