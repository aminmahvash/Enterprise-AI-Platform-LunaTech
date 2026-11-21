from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/sql_agent/semantic_catalog.py';s=p.read_text(encoding='utf-8').replace('''        # New activation in this round is Incident only. Existing approved
        # dependencies may serve its bounded reads, not standalone chat.''','''        # Stage 2 owner scope: existing sales sources and record-bound notes.
        # No pending source or unrelated activity data becomes executable.''');p.write_text(s,encoding='utf-8',newline='\n')
