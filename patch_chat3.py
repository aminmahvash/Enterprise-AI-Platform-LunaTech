with open("backend/app/services/chat_service.py", "r", encoding="utf-8") as f:
    c = f.read()

c = c.replace('elif route in ("INCIDENT_N_LATEST_SQL", "INCIDENT_CUSTOMER_SQL"):',
              'elif route in ("INCIDENT_N_LATEST_SQL", "INCIDENT_CUSTOMER_SQL", "INCIDENT_TOPIC_SEARCH_SQL"):')

with open("backend/app/services/chat_service.py", "w", encoding="utf-8") as f:
    f.write(c)
