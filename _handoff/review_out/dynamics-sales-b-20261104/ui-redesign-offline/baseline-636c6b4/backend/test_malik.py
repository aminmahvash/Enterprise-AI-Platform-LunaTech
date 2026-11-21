import sys
sys.path.insert(0, '.')
from app.services.incident_sql import IncidentSqlService

xc = IncidentSqlService.extract_entity_candidate

# Test مالک pattern still returns owner hint
result1 = xc('صبا شیخی مالک چند تیکته؟')
result2 = xc('حسین نظری مالک چند تیکت است؟')
result3 = xc('آقای سراج چند تیکت دارد؟')

with open('malik_output.txt', 'w', encoding='utf-8') as f:
    f.write(f"مالک pattern: {result1}\n")
    f.write(f"مالک pattern 2: {result2}\n")
    f.write(f"Honorific pattern: {result3}\n")