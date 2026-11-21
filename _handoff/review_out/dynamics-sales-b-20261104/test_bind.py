import sys
sys.path.insert(0, r"C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend")
from sqlglot import parse_one
import datetime

bounds = (datetime.datetime(2026, 11, 4, 0, 0), datetime.datetime(2026, 11, 7, 0, 0))
sql = 'SELECT TOP 10 [IncidentId] FROM dbo.Incident WHERE [StateCode] IN (?) AND [CreatedOn] >= ? AND [CreatedOn] < ?'
params = [0, bounds[0], bounds[1]]

def format_literal(val):
    if hasattr(val, 'isoformat'):
        return f"'{val.isoformat()}'"
    elif isinstance(val, (int, float)):
        return str(val)
    elif isinstance(val, str):
        return "'" + val.replace("'", "''") + "'"
    return f"'{val}'"

concrete_sql = sql
for p in params:
    concrete_sql = concrete_sql.replace('?', format_literal(p), 1)

print('concrete_sql:', concrete_sql)
proof = parse_one(concrete_sql, read='tsql')
print('proof sql:', proof.sql(dialect='tsql'))
from app.sql_agent.semantic_request import validate_date_range
validate_date_range(proof, 'CreatedOn', bounds[0].isoformat(), bounds[1].isoformat())
print('PASSED!')
