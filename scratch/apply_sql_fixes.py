# Update backend/app/services/incident_sql.py
with open('backend/app/services/incident_sql.py', 'r', encoding='utf-8') as f:
    code = f.read()

# Fix customer_summary count_sql
bad_chunk = """        count_id_col = self._qi(columns.get("incident_id", "IncidentId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(count_sql, all_params, table, max_rows=1)"""
good_chunk = """        count_id_col = self._qi(columns.get("incident_id", "IncidentId"))
        count_sql = f"SELECT COUNT_BIG({count_id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(count_sql, all_params, table, max_rows=1)"""

if bad_chunk in code:
    code = code.replace(bad_chunk, good_chunk)
elif bad_chunk.replace('\n', '\r\n') in code:
    code = code.replace(bad_chunk.replace('\n', '\r\n'), good_chunk.replace('\n', '\r\n'))
else:
    print("Warning: customer_summary chunk not matched directly")

# Fix count_by_customer count_id_col
bad_cbc = """        id_col = self._qi(columns.get("opportunity_id", "OpportunityId"))
        sql = f"SELECT COUNT_BIG({id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(sql, params, table, max_rows=1)"""
good_cbc = """        count_id_col = self._qi(columns.get("incident_id", "IncidentId"))
        sql = f"SELECT COUNT_BIG({count_id_col}) AS [total_count] FROM {qualified} WHERE {' AND '.join(where_parts)}{date_clause}"
        rows, meta = self._execute(sql, params, table, max_rows=1)"""

if bad_cbc in code:
    code = code.replace(bad_cbc, good_cbc)
elif bad_cbc.replace('\n', '\r\n') in code:
    code = code.replace(bad_cbc.replace('\n', '\r\n'), good_cbc.replace('\n', '\r\n'))
else:
    print("Warning: count_by_customer chunk not matched directly")

with open('backend/app/services/incident_sql.py', 'w', encoding='utf-8', newline='') as f:
    f.write(code)
print("incident_sql.py updated")
