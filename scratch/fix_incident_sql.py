with open('backend/app/services/incident_sql.py', 'r', encoding='utf-8') as f:
    text = f.read()

target = 'id_col = self._qi(columns.get("opportunity_id", "OpportunityId"))\n        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified} WHERE {\' AND \'.join(where_parts)}{date_clause}"'
if target not in text:
    target = target.replace('\n', '\r\n')

if target in text:
    repl = target.replace('"opportunity_id", "OpportunityId"', '"incident_id", "IncidentId"')
    text = text.replace(target, repl, 1)
    with open('backend/app/services/incident_sql.py', 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print("SUCCESS")
else:
    print("NOT FOUND")
