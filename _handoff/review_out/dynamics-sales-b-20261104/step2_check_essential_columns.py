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

essential_map = {
    'Incident': ['IncidentId', 'TicketNumber', 'Title', 'CustomerId', 'CustomerIdType', 'CustomerIdName', 'OwnerId', 'OwnerIdName', 'StateCode', 'StatusCode', 'PriorityCode', 'CreatedOn', 'ModifiedOn'],
    'Account': ['AccountId', 'Name', 'AccountNumber', 'Telephone1', 'OwnerId', 'OwnerIdName', 'CreatedOn', 'ModifiedOn'],
    'Contact': ['ContactId', 'FullName', 'FirstName', 'LastName', 'EMailAddress1', 'Telephone1', 'ParentCustomerId', 'ParentCustomerIdType', 'OwnerId', 'OwnerIdName', 'CreatedOn', 'ModifiedOn'],
    'SystemUser': ['SystemUserId', 'FullName', 'DomainName', 'InternalEMailAddress', 'IsDisabled'],
    'LeadBase': ['LeadId', 'FullName', 'Subject', 'CompanyName', 'QualifyingOpportunityId', 'OwnerId', 'OwnerIdName', 'StatusCode', 'CreatedOn', 'ModifiedOn'],
    'OpportunityBase': ['OpportunityId', 'Name', 'CustomerId', 'CustomerIdType', 'CustomerIdName', 'OwnerId', 'OwnerIdName', 'StateCode', 'StatusCode', 'EstimatedValue', 'ActualCloseDate', 'CreatedOn', 'ModifiedOn'],
    'QuoteBase': ['QuoteId', 'QuoteNumber', 'Name', 'CustomerId', 'CustomerIdType', 'OwnerId', 'StateCode', 'StatusCode', 'TotalAmount', 'TransactionCurrencyId', 'OpportunityId', 'CreatedOn'],
    'QuoteDetailBase': ['QuoteDetailId', 'QuoteId', 'ProductId', 'Quantity', 'PricePerUnit', 'ExtendedAmount', 'LineItemNumber', 'UoMId', 'CreatedOn'],
    'SalesOrderBase': ['SalesOrderId', 'OrderNumber', 'Name', 'CustomerId', 'CustomerIdType', 'OwnerId', 'StateCode', 'StatusCode', 'TotalAmount', 'TransactionCurrencyId', 'QuoteId', 'OpportunityId', 'CreatedOn'],
    'SalesOrderDetailBase': ['SalesOrderDetailId', 'SalesOrderId', 'ProductId', 'Quantity', 'PricePerUnit', 'ExtendedAmount', 'LineItemNumber', 'UoMId', 'CreatedOn'],
    'InvoiceBase': ['InvoiceId', 'InvoiceNumber', 'Name', 'CustomerId', 'CustomerIdType', 'OwnerId', 'StateCode', 'StatusCode', 'TotalAmount', 'TransactionCurrencyId', 'SalesOrderId', 'OpportunityId', 'CreatedOn'],
    'InvoiceDetailBase': ['InvoiceDetailId', 'InvoiceId', 'ProductId', 'Quantity', 'PricePerUnit', 'ExtendedAmount', 'LineItemNumber', 'UoMId', 'CreatedOn'],
    'OpportunityProductBase': ['OpportunityProductId', 'OpportunityId', 'ProductId', 'Quantity', 'PricePerUnit', 'ExtendedAmount', 'LineItemNumber', 'UoMId', 'CreatedOn'],
    'ProductBase': ['ProductId', 'ProductNumber', 'Name', 'Price', 'DefaultUoMId', 'CreatedOn'],
    'TransactionCurrencyBase': ['TransactionCurrencyId', 'ISOCurrencyCode', 'CurrencyName', 'CurrencyPrecision', 'CurrencySymbol'],
    'AnnotationBase': ['AnnotationId', 'ObjectId', 'ObjectTypeCode', 'Subject', 'NoteText', 'CreatedOn'],
    'ActivityPointerBase': ['ActivityId', 'ActivityTypeCode', 'RegardingObjectId', 'RegardingObjectTypeCode', 'Subject', 'Description', 'OwnerId', 'CreatedOn'],
    'ActivityPartyBase': ['ActivityPartyId', 'ActivityId', 'PartyId', 'PartyObjectTypeCode', 'ParticipationTypeMask'],
    'StringMapBase': ['StringMapId', 'ObjectTypeCode', 'AttributeName', 'AttributeValue', 'Value', 'LangId'],
    'SubjectBase': ['SubjectId', 'Title', 'ParentSubject'],
    'UoMBase': ['UoMId', 'Name', 'UoMScheduleId'],
    'ContractBase': ['ContractId', 'ContractNumber', 'Title', 'CustomerId', 'CustomerIdType', 'StateCode', 'StatusCode', 'TotalAmount', 'ActiveOn', 'ExpiresOn'],
    'ContractDetailBase': ['ContractDetailId', 'ContractId', 'Title', 'Price', 'Net', 'ActiveOn', 'ExpiresOn'],
    'EntitlementBase': ['EntitlementId', 'Name', 'CustomerId', 'CustomerIdType', 'StateCode', 'StatusCode', 'RemainingTerms', 'TotalTerms', 'StartDate', 'EndDate']
}

report = []
for obj, cols in essential_map.items():
    placeholders = ','.join('?' for _ in cols)
    sql = f"""
    SELECT c.name AS col_name,
           HAS_PERMS_BY_NAME(QUOTENAME('dbo') + '.' + QUOTENAME('{obj}'), 'OBJECT', 'SELECT', c.name, 'COLUMN') AS can_select
    FROM sys.columns c
    WHERE c.object_id = OBJECT_ID('dbo.[{obj}]') AND c.name IN ({placeholders})
    """
    rows = q(sql, cols)
    perm_map = {r['col_name']: r['can_select'] for r in rows}
    
    missing_cols = [c for c in cols if c not in perm_map]
    denied_cols = [c for c in cols if perm_map.get(c) == 0]
    allowed_cols = [c for c in cols if perm_map.get(c) == 1]
    
    report.append({
        'object': obj,
        'total_essential': len(cols),
        'allowed_count': len(allowed_cols),
        'denied_count': len(denied_cols),
        'missing_count': len(missing_cols),
        'denied_cols': denied_cols,
        'missing_cols': missing_cols
    })

print(f"{'Object':25} | {'Allowed':8} | {'Denied':8} | {'Missing':8} | Notes")
print("-" * 80)
for r in report:
    notes = []
    if r['denied_cols']: notes.append(f"DENIED: {r['denied_cols']}")
    if r['missing_cols']: notes.append(f"MISSING: {r['missing_cols']}")
    print(f"{r['object']:25} | {r['allowed_count']:8} | {r['denied_count']:8} | {r['missing_count']:8} | {', '.join(notes) if notes else 'ALL ESSENTIAL ALLOWED'}")

(OUT / 'step2_essential_columns_report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
conn.close()
