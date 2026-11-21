from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/test_golden_offline.py';s=p.read_text(encoding='utf-8')
start=s.index('def _fake_sql_execute(');end=s.index('\ndef _fake_company_read',start)
s=s[:start]+'''def _fake_sql_execute(self, sql, params, table, max_rows):
    from test_offline_guard import CALL_SPY
    from offline_sql_fixture import execute
    CALL_SPY.append(dict(service='incident_sql',sql=sql,params=params,table=table))
    def physical(mapping, records):
        columns=list(dict.fromkeys(mapping[2].values()))
        return columns,[{col:record.get(role) for role,col in mapping[2].items()} for record in records]
    sm=[]
    for object_code, entries in _maps().items():
        for code,languages in entries.items():
            for language,label in languages.items():
                sm.append(dict(ObjectTypeCode=int(object_code),AttributeName='statuscode',AttributeValue=int(code),LangId=int(language),Value=label))
    for code,label in ((0,'فعال'),(1,'حل شده'),(2,'لغو شد')):
        sm.append(dict(ObjectTypeCode=112,AttributeName='statecode',AttributeValue=code,LangId=1065,Value=label))
    sm_columns=['ObjectTypeCode','AttributeName','AttributeValue','LangId','Value','StringMapId']
    tables={'Incident':physical(INC_MAP,INCIDENTS),
            'OpportunityBase':physical(OPP_MAP,OPPORTUNITIES),
            'LeadBase':physical(LEAD_MAP,LEADS),
            'StringMap':(sm_columns,sm),'StringMapBase':(sm_columns,sm)}
    rows=execute(sql,params,tables)
    return rows,dict(source_type='stub',table=table,query_executed=True)

''' +s[end:]
# Synthetic population is explicit fixture data, never a query fallback.
s=s.replace('OPPORTUNITIES = [OPP_NF_WON, OPP_NF_OPEN, OPP_SATIN_WON]', """OPPORTUNITIES = [OPP_NF_WON, OPP_NF_OPEN, OPP_SATIN_WON] + [
    dict(opportunity_id=str(uuid.UUID(int=20000+i)),name='BACKGROUND_OPPORTUNITY',
         customer_id=None,customer=None,customer_type=None,status_code=1,
         estimated_value=None,created_on=_TODAY_ISO,owner=None)
    for i in range(147)]""")
s=s.replace('LEADS = [LEAD_NF_NEW, LEAD_NF_UNREACHED, LEAD_CONTACTED]', """LEADS = [LEAD_NF_NEW, LEAD_NF_UNREACHED, LEAD_CONTACTED] + [
    dict(lead_id=str(uuid.UUID(int=30000+i)),full_name='BACKGROUND_LEAD',
         company_name=None,subject='BACKGROUND_LEAD',status_code=1,created_on=_TODAY_ISO)
    for i in range(347)]""")
s=s.replace('INCIDENTS = [INC_CAS1, INC_CAS2, INC_TODAY, INC_SATIN]', """INCIDENTS = [INC_CAS1, INC_CAS2, INC_TODAY, INC_SATIN]
for _n,_record in enumerate(INCIDENTS,1):
    _record['incident_id']=str(uuid.UUID(int=10000+_n))
""")
s=s.replace('"ticket": "TicketNumber",','"incident_id": "IncidentId",\n        "ticket": "TicketNumber",',1)
s=s.replace('root_ds = Path(__file__).resolve().parent / "golden_dataset.json"\n    backend_ds = Path(__file__).resolve().parent / "backend" / "golden_dataset.json"\n    dataset_path = backend_ds if backend_ds.exists() and not root_ds.exists() else root_ds', 'dataset_path = Path(__file__).resolve().parent / "golden_dataset.json"')
p.write_text(s,encoding='utf-8',newline='\n')
(r/'test_golden_offline.py').write_text('''"""Compatibility entry point; canonical runner is backend/test_golden_offline.py."""
from pathlib import Path
import runpy
if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parent/'backend/test_golden_offline.py'),run_name='__main__')
''',encoding='utf-8',newline='\n')
