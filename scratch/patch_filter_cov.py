with open('backend/app/services/filter_coverage.py', 'r', encoding='utf-8') as f:
    text = f.read()

target = """    elif route_name.startswith("LEAD_"):
        # Full aliases (not the router subset): a variant the router does
        # not map (e.g. «نکردیم») is still a question-side condition no plan
        # covers, so it must surface as missing, never be silently ignored.
        namespaces = [("lead", crm_vocabulary.LEAD_STATUS_ALIASES, crm_vocabulary.LEAD_PRECEDENCE)]
    else:"""

repl = """    elif route_name.startswith("LEAD_"):
        # Full aliases (not the router subset): a variant the router does
        # not map (e.g. «نکردیم») is still a question-side condition no plan
        # covers, so it must surface as missing, never be silently ignored.
        namespaces = [("lead", crm_vocabulary.LEAD_STATUS_ALIASES, crm_vocabulary.LEAD_PRECEDENCE)]
    elif route_name.startswith("INCIDENT_"):
        # Incident routes do not share Opportunity or Lead CRM status namespaces
        namespaces = []
    else:"""

if target in text:
    text = text.replace(target, repl, 1)
    with open('backend/app/services/filter_coverage.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("REPLACED")
elif target.replace('\n', '\r\n') in text:
    text = text.replace(target.replace('\n', '\r\n'), repl.replace('\n', '\r\n'), 1)
    with open('backend/app/services/filter_coverage.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("REPLACED CRLF")
else:
    print("TARGET NOT FOUND")
