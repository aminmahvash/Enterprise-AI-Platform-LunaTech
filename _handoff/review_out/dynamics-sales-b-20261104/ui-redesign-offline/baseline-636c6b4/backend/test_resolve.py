import sys
sys.path.insert(0, '.')
from app.services.incident_sql import IncidentSqlService

# Need to create an instance to call resolve_entity (it's not static)
service = IncidentSqlService()

test_cases = [
    'مدیران صنعت چند تیکت داره؟',
    'مدیران صنعت چند تیکت دارد؟',
    'مدیران صنعت چند تیکت دارد',
    'نیرو فراب چند تیکت دارد',
    'مدیران صنیعت چند تیکت دارد؟',
    'تعداد تیکت نیرو فراب',
    'رضایی چند تیکت دارد؟',
    '؟',
]

with open('resolve_output.txt', 'w', encoding='utf-8') as f:
    for tc in test_cases:
        result = service.resolve_entity(tc)
        f.write(f'{repr(tc)} -> {result}\n')