from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/app/sql_agent/incident_natural.py';s=p.read_text(encoding='utf-8');assert "if not policy or meta.get('entity') not in ('incident','opportunity','lead')" in s;s=s.replace("if not policy or meta.get('entity') not in ('incident','opportunity','lead')","if not policy or meta.get('entity')!='incident'");p.write_text(s,encoding='utf-8',newline='\n')
p=r/'backend/test_semantic_catalog_admin.py';s=p.read_text(encoding='utf-8');s=s.replace("self.assertEqual(self.store.apply(self.snapshot).chat_entities,('incident',))", "self.assertEqual(self.store.apply(self.snapshot).chat_entities,('incident','opportunity','lead'))\n        self.assertNotIn('activitypointer',self.store.apply(self.snapshot).sources)")
s=s.replace("self.assertNotIn('annotation',first.sources)", "self.assertIn('annotation',first.sources)  # Stage 2: record-scoped note tool.\n        self.assertNotIn('activitypointer',first.sources)")
p.write_text(s,encoding='utf-8',newline='\n')
base=Path(r'C:\Lunatech\review_out\dynamics-stage2-20261101')
s=(base/'offline_bootstrap.py').read_text(encoding='utf-8');assert "SQL_AGENT_ENABLED='false'" in s;s=s.replace("SQL_AGENT_ENABLED='false'", "SQL_AGENT_ENABLED='true'");(base/'offline_bootstrap_agent_enabled.py').write_text(s,encoding='utf-8')

