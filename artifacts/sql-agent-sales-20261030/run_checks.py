import sys
from pathlib import Path
runner=Path('C:/Lunatech/Enterprise-AI-Platform-LunaTech/artifacts/sql-agent-stabilization-20261027/run_acceptance.py')
code=runner.read_text(encoding='utf-8')
old="'test_conversation_continuity.py'):"
assert code.count(old)==1
code=code.replace(old,"'test_conversation_continuity.py','test_incident_natural_catalog.py','test_semantic_catalog_admin.py','test_owner_language_followups.py','test_owner_public_streaming.py','test_sales_context_continuity.py','test_dynamics_metadata_pipeline.py','test_shared_conversational_agent.py'):")
exec(compile(code,str(runner),'exec'),dict(__name__='__main__',__file__=str(runner)))


