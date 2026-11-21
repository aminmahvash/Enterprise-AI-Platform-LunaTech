import sys
import io
sys.path.insert(0, '.')
from app.services.incident_sql import IncidentSqlService

# Test the extraction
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

with open('extract_output.txt', 'w', encoding='utf-8') as f:
    for tc in test_cases:
        result = IncidentSqlService.extract_entity_candidate(tc)
        f.write(f'{repr(tc)} -> {result}\n')