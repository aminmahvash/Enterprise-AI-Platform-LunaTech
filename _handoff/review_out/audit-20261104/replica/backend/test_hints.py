import sys
import io
sys.path.insert(0, '.')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from app.services.incident_sql import IncidentSqlService

xc = IncidentSqlService.extract_entity_candidate

# Test explicit patterns still return correct hint
test_cases = [
    # Explicit owner patterns
    ('صبا شیخی مالک چند تیکته؟', 'owner', 'صبا شیخی'),
    ('حسین نظری مسئول تیکت', 'owner', 'حسین نظری'),
    ('آقای سراج چند تیکت دارد؟', 'owner', 'سراج'),
    ('رضایی پاسخ داده', 'owner', 'رضایی'),
    
    # Explicit customer patterns
    ('مشتری نیرو فراب چند تیکت دارد؟', 'customer', 'نیرو فراب'),
    ('شرکت تشک پارسینا تیکت', 'customer', 'تشک پارسینا'),
    
    # Ambiguous patterns (should return None hint)
    ('مدیران صنعت چند تیکت دارد؟', None, 'مدیران صنعت'),
    ('نیرو فراب چند تیکت دارد', None, 'نیرو فراب'),
    ('رضایی چندتاست', None, 'رضایی'),
]

print("Testing hint preservation:")
for tc, exp_hint, exp_name in test_cases:
    result = xc(tc)
    passed = result is not None and result[0] == exp_hint and result[1] == exp_name
    status = "PASS" if passed else "FAIL"
    print(f"  [{status}] {repr(tc)} -> expected=({exp_hint}, {repr(exp_name)}), got={result}")