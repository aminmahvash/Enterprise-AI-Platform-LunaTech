with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

target = 'logger.warning("[INCIDENT_FOLLOWUP] failed request_id=%s type=%s",\n                           rid or "-", type(exc).__name__)'
replace = 'logger.warning("[INCIDENT_FOLLOWUP] failed request_id=%s type=%s EXC=%s",\n                           rid or "-", type(exc).__name__, str(exc))'

c = c.replace(target, replace)

target2 = 'logger.warning("[INCIDENT_SQL] failed request_id=%s type=%s",\n                           rid or "-", type(exc).__name__)'
replace2 = 'logger.warning("[INCIDENT_SQL] failed request_id=%s type=%s EXC=%s",\n                           rid or "-", type(exc).__name__, str(exc))'

c = c.replace(target2, replace2)

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
