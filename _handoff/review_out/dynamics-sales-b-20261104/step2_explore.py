import sys, pathlib
sys.stdout.reconfigure(encoding='utf-8')
CANON = pathlib.Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech')
OUT = pathlib.Path('C:/Lunatech/review_out/dynamics-sales-b-20261104')
sys.path.insert(0, str(CANON / 'backend/.venv/Lib/site-packages'))
sys.path.insert(0, str(OUT))
from budget_guard import reserve
import pyodbc
from dotenv import dotenv_values

values = dotenv_values(CANON / '.env')
dsn = values.get('SQL_AGENT_READONLY_DSN')
conn = pyodbc.connect(dsn, readonly=True, autocommit=False, timeout=15)
reserve('native_sql', 'step2_probe')
cur = conn.cursor()
cur.execute("""
SELECT ActivityTypeCode, COUNT_BIG(*) AS type_count 
FROM dbo.ActivityPointerBase 
GROUP BY ActivityTypeCode 
ORDER BY type_count DESC
""")
rows = cur.fetchall()
print("ActivityTypeCode distribution in ActivityPointerBase:")
for r in rows:
    print(f"  ActivityTypeCode {r[0]}: {r[1]} records")
conn.close()
