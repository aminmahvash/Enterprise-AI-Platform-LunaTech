from pathlib import Path
root=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=root/'backend/app/sql_agent/incident_natural.py';s=p.read_text(encoding='utf-8');s=s.replace('اولین|دومین|سومین)', 'اولین|دومین|سومین|اول|دوم|سوم)');p.write_text(s,encoding='utf-8',newline='\n')
p=root/'backend/app/sql_agent/language_interpreter.py';s=p.read_text(encoding='utf-8').replace("'second':'دومی دومیش دومین'", "'second':'دومی دومیش دومین دوم'").replace("'first':'اولی اولیش اولین'", "'first':'اولی اولیش اولین اول'").replace("'third':'سومی سومیش سومین'", "'third':'سومی سومیش سومین سوم'");p.write_text(s,encoding='utf-8',newline='\n')
p=root/'backend/app/sql_agent/owner_tools.py';s=p.read_text(encoding='utf-8').replace("limit=limit, sort_by=sort, refinable=False", "limit=10 if count else limit, sort_by=sort, refinable=False");p.write_text(s,encoding='utf-8',newline='\n')
p=root/'backend/app/services/chat_service.py';s=p.read_text(encoding='utf-8').replace("isinstance(exc,(SqlAccessDenied,PermissionError)) else", "isinstance(exc,(SqlAccessDenied,PermissionError)) or getattr(exc,'reason','')=='permission' else");p.write_text(s,encoding='utf-8',newline='\n')
