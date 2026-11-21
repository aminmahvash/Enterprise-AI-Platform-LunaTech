from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/test_stage2_owner_tools.py';s=p.read_text(encoding='utf-8').replace("Subject='LEAD_SENTINEL',StateCode=0,StatusCode=n", "Subject='LEAD_SENTINEL',StateCode=0 if n==1 else 1,StatusCode=n").replace("('تعداد سرنخهای جدید',1)","('تعداد سرنخهای باز',1)");p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_golden_offline.py';s=p.read_text(encoding='utf-8').replace('for language,label in languages.items():','for language,label in languages:');s=s.replace('record.get(role) for role,col',"record.get(role,record.get({'created':'created_on','firstname':'first_name','lastname':'full_name','companyname':'company_name','company':'company_name'}.get(role,role))) for role,col")
p.write_text(s,encoding='utf-8',newline='\n')
