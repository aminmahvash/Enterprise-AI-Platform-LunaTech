with open("backend/test_phase3_package4_qa.py", "r", encoding="utf-8") as f:
    c = f.read()

c = c.replace('session_id="test_session_1", turn_version=2', 'session_id="test_session_1"')

with open("backend/test_phase3_package4_qa.py", "w", encoding="utf-8") as f:
    f.write(c)
