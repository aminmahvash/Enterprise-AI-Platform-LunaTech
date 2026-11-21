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

targets = [
    # Views
    ('Incident', 'VIEW', 'IncidentId'),
    ('Account', 'VIEW', 'AccountId'),
    ('Contact', 'VIEW', 'ContactId'),
    ('SystemUser', 'VIEW', 'SystemUserId'),
    # Sales Base tables
    ('LeadBase', 'USER_TABLE', 'LeadId'),
    ('OpportunityBase', 'USER_TABLE', 'OpportunityId'),
    ('QuoteBase', 'USER_TABLE', 'QuoteId'),
    ('QuoteDetailBase', 'USER_TABLE', 'QuoteDetailId'),
    ('SalesOrderBase', 'USER_TABLE', 'SalesOrderId'),
    ('SalesOrderDetailBase', 'USER_TABLE', 'SalesOrderDetailId'),
    ('InvoiceBase', 'USER_TABLE', 'InvoiceId'),
    ('InvoiceDetailBase', 'USER_TABLE', 'InvoiceDetailId'),
    ('OpportunityProductBase', 'USER_TABLE', 'OpportunityProductId'),
    # Reference & Activity Base tables
    ('ProductBase', 'USER_TABLE', 'ProductId'),
    ('TransactionCurrencyBase', 'USER_TABLE', 'TransactionCurrencyId'),
    ('AnnotationBase', 'USER_TABLE', 'AnnotationId'),
    ('ActivityPointerBase', 'USER_TABLE', 'ActivityId'),
    ('StringMapBase', 'USER_TABLE', 'StringMapId'),
    ('ActivityPartyBase', 'USER_TABLE', 'ActivityPartyId'),
    ('SubjectBase', 'USER_TABLE', 'SubjectId'),
    ('UoMBase', 'USER_TABLE', 'UoMId'),
    ('EmailBase', 'USER_TABLE', 'ActivityId'),
    ('PhoneCallBase', 'USER_TABLE', 'ActivityId'),
    ('ContractBase', 'USER_TABLE', 'ContractId'),
    ('ContractDetailBase', 'USER_TABLE', 'ContractDetailId'),
    ('EntitlementBase', 'USER_TABLE', 'EntitlementId'),
]

results = []
for name, kind, id_col in targets:
    sql = f"SELECT COUNT_BIG(*) AS total_count, COUNT_BIG(DISTINCT [{id_col}]) AS unique_id_count FROM dbo.[{name}]"
    try:
        res = q(sql)[0]
        is_unique = (res['total_count'] == res['unique_id_count'])
        results.append({
            'name': name,
            'kind': kind,
            'status': 'SUCCESS',
            'total_count': res['total_count'],
            'unique_id_count': res['unique_id_count'],
            'is_unique': is_unique
        })
    except Exception as exc:
        err_msg = str(exc)
        code = 'DENIED_229' if '229' in err_msg else ('DENIED_230' if '230' in err_msg else 'ERROR')
        results.append({
            'name': name,
            'kind': kind,
            'status': code,
            'error': err_msg[:120]
        })

print(f"{'Name':25} | {'Kind':10} | {'Status':12} | {'Total':8} | {'Unique IDs':10} | {'1:1 Unique?'}")
print("-" * 80)
for r in results:
    if r['status'] == 'SUCCESS':
        print(f"{r['name']:25} | {r['kind']:10} | {r['status']:12} | {r['total_count']:8} | {r['unique_id_count']:10} | {r['is_unique']}")
    else:
        print(f"{r['name']:25} | {r['kind']:10} | {r['status']:12} | {'-':8} | {'-':10} | -")

(OUT / 'step2_counts_results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
conn.close()
