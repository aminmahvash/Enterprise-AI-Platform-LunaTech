import sys
import io
sys.path.insert(0, r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend')
from app.services.question_router import get_question_router, QuestionRoute

router = get_question_router()
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# Anti-collision tests
anti_collision = [
    # Ticket patterns should NOT match opportunity logic
    ('نیرو فراب چند تیکت دارد؟', QuestionRoute.INCIDENT_OWNER_SQL),
    ('چند تیکت داریم؟', QuestionRoute.INCIDENT_COUNT_SQL),
    ('تیکت‌های نیرو فراب', QuestionRoute.INCIDENT_CUSTOMER_SQL),
    ('تیکت‌های باز نیرو فراب', QuestionRoute.INCIDENT_CUSTOMER_SQL),  # "باز" is also opportunity status but should be ticket
    
    # Opportunity patterns should NOT match ticket logic
    ('نیرو فراب چند فرصت دارد؟', QuestionRoute.OPPORTUNITY_COUNT_SQL),
    ('فرصت‌های نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
    ('فرصت‌های باز نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
    ('فرصت‌های برنده نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
    
    # Mixed - ticket count with opportunity status words
    ('تعداد تیکت‌های باز نیرو فراب', QuestionRoute.INCIDENT_CUSTOMER_SQL),
    ('تعداد فرصت‌های باز نیرو فراب', QuestionRoute.OPPORTUNITY_COUNT_SQL),
    
    # Write intent with ticket context
    ('تیکت CAS-12345 ببند', QuestionRoute.WRITE_REFUSAL),
    ('تیکت CAS-12345 حذف کن', QuestionRoute.WRITE_REFUSAL),
    
    # Write intent with company context
    ('شرکت ABC حذف کن', QuestionRoute.WRITE_REFUSAL),
    ('شرکت ABC آپدیت کن', QuestionRoute.WRITE_REFUSAL),
    
    # Write intent with opportunity context
    ('فرصت XYZ ببندش', QuestionRoute.WRITE_REFUSAL),
    
    # Write intent WITHOUT CRM context should NOT trigger refusal
    ('این فایل را ببند', QuestionRoute.SQL_AGENT),  # No CRM terms
    ('برنامه را ببند', QuestionRoute.SQL_AGENT),    # No CRM terms
]

print('Anti-collision tests:')
for q, expected in anti_collision:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Additional FIX A edge cases
print()
print('Additional FIX A edge cases:')
extra_tests = [
    ('تعداد فرصت‌های نیرو فراب', QuestionRoute.OPPORTUNITY_COUNT_SQL),  # explicit count
    ('چند فرصت نیرو فراب دارد؟', QuestionRoute.OPPORTUNITY_COUNT_SQL),  # count phrasing
    ('فرصت‌های لغو شده نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),  # status filtered list
    ('فرصت‌های در جریان نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),  # status filtered list
    ('فرصت‌های پیش‌فروش نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),  # status filtered list
]

for q, expected in extra_tests:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')