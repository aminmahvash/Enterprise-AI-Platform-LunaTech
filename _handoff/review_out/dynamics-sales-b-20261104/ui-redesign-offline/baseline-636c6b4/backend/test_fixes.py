import sys
import io
sys.path.insert(0, r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend')
from app.services.question_router import get_question_router, QuestionRoute
from app.services.incident_sql import IncidentSqlService

router = get_question_router()

# Use UTF-8 stdout
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# Test FIX A: Opportunity questions
tests = [
    ('نیرو فراب چند فرصت داره؟', QuestionRoute.OPPORTUNITY_COUNT_SQL),
    ('فرصت‌های نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
    ('فرصت‌های باز نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
    ('لیست فرصت‌های نیرو فراب', QuestionRoute.OPPORTUNITY_LIST_SQL),
]

print('FIX A - Opportunity questions:')
for q, expected in tests:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Test FIX B: Company 360 with trailing verbs
tests_b = [
    ('شرکت نیرو فراب را توضیح بده', QuestionRoute.COMPANY_360),
]

print()
print('FIX B - Company 360 with trailing verbs:')
for q, expected in tests_b:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Test FIX C: Honorific in list form
tests_c = [
    ('تیکت های خانم رضایی را نشان بده', QuestionRoute.INCIDENT_CUSTOMER_SQL),
]

print()
print('FIX C - Honorific in list form:')
for q, expected in tests_c:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Test FIX D: Write intent refusal
tests_d = [
    ('تیکت CAS-03292 حل شد ببندش', QuestionRoute.WRITE_REFUSAL),
    ('تیکت CAS-03292 ببند', QuestionRoute.WRITE_REFUSAL),
    ('شرکت نیرو فراب حذف کن', QuestionRoute.WRITE_REFUSAL),
]

print()
print('FIX D - Write intent refusal:')
for q, expected in tests_d:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Test small fix: Partial CAS
tests_e = [
    ('فعالیت های تیکت CAS-03743', QuestionRoute.TICKET_THREAD),
    ('تیکت CAS-03743 چیست؟', QuestionRoute.INCIDENT_TICKET_SQL),
]

print()
print('Small fix - Partial CAS:')
for q, expected in tests_e:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')

# Test regressions
regressions = [
    ('چند تیکت داریم در مجموع؟', QuestionRoute.INCIDENT_COUNT_SQL),
    ('فعالیت های تیکت CAS-03751-N9Z9W8 را نشان دهید', QuestionRoute.TICKET_THREAD),
    ('اطلاعات شرکت نیرو فراب پاسرگاد', QuestionRoute.COMPANY_360),
    ('تیکت نیرو فراب را لیست کن', QuestionRoute.INCIDENT_CUSTOMER_SQL),
    ('اینسیدنت چیه', QuestionRoute.DEFINITION),
    ('نیرو فراب چند تیکت داره؟', QuestionRoute.INCIDENT_OWNER_SQL),
    ('چند تیکت داریم؟', QuestionRoute.INCIDENT_COUNT_SQL),
]

print()
print('Regression tests:')
for q, expected in regressions:
    result = router.classify(q).route
    status = 'PASS' if result == expected else 'FAIL'
    print(f'{status} {q!r} -> {result.value} (expected {expected.value})')