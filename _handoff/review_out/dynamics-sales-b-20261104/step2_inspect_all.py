import sys, pathlib, json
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

def q(sql, params=(), stage='step2_probe'):
    reserve('native_sql', stage)
    cur = conn.cursor()
    try:
        cur.execute(sql, *params)
        if cur.description:
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        return []
    finally:
        cur.close()

# Let's inspect all tables and views in dbo
sql = """
SELECT o.name AS obj_name, o.type_desc,
       COUNT(c.column_id) AS total_cols,
       SUM(HAS_PERMS_BY_NAME(QUOTENAME('dbo') + '.' + QUOTENAME(o.name), 'OBJECT', 'SELECT', c.name, 'COLUMN')) AS can_select_cols
FROM sys.objects o
JOIN sys.columns c ON c.object_id = o.object_id
WHERE o.schema_id = SCHEMA_ID('dbo') 
  AND o.type IN ('U', 'V')
  AND (
       o.name IN ('Account', 'AccountBase', 'Contact', 'ContactBase', 'Incident', 'IncidentBase',
                  'Lead', 'LeadBase', 'Opportunity', 'OpportunityBase', 'Quote', 'QuoteBase',
                  'SalesOrder', 'SalesOrderBase', 'Invoice', 'InvoiceBase',
                  'OpportunityProduct', 'OpportunityProductBase', 'QuoteDetail', 'QuoteDetailBase',
                  'SalesOrderDetail', 'SalesOrderDetailBase', 'InvoiceDetail', 'InvoiceDetailBase',
                  'Product', 'ProductBase', 'TransactionCurrency', 'TransactionCurrencyBase',
                  'SystemUser', 'SystemUserBase', 'Annotation', 'AnnotationBase',
                  'Email', 'EmailBase', 'PhoneCall', 'PhoneCallBase',
                  'ActivityPointer', 'ActivityPointerBase', 'ActivityParty', 'ActivityPartyBase',
                  'Subject', 'SubjectBase', 'UoM', 'UoMBase', 'StringMap', 'StringMapBase',
                  'Contract', 'ContractBase', 'ContractDetail', 'ContractDetailBase',
                  'Entitlement', 'EntitlementBase')
       OR o.name LIKE 'Filtered%'
  )
GROUP BY o.name, o.type_desc
ORDER BY o.name
"""
rows = q(sql)
print(f"Total objects found: {len(rows)}")
for r in rows:
    if r['can_select_cols'] is not None and r['can_select_cols'] > 0 or r['type_desc'] in ('USER_TABLE', 'VIEW'):
        print(f"{r['obj_name']:35} | {r['type_desc']:12} | total={r['total_cols']:3} | selectable={r['can_select_cols']}")

conn.close()
