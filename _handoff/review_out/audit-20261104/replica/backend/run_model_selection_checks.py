"""Run the selected isolated regressions in fresh processes, preserving evidence."""
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

root = Path(__file__).resolve().parent.parent
python = root / 'backend/.venv/Scripts/python.exe'
output = root / 'data/model-selection-checks' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
output.mkdir(parents=True, exist_ok=False)
modules = ['test_sql_safety_contract', 'test_sql_readonly_timeout', 'test_sql_agent_chat_contract',
           'test_sql_agent_sources', 'test_sql_agent_validator_contract', 'test_sql_agent_mock_path']
commands = []
for module in modules:
    bootstrap = ("import sys;from pathlib import Path;sys.path[:0]=[str(Path.cwd()/'backend'),"
                 "str(Path.cwd()/'backend/.venv/Lib/site-packages')];import test_sql_agent_chat_contract;"
                 "import unittest;unittest.main(module=" + repr(module) + ",verbosity=1)")
    commands.append((module, [str(python), '-I', '-S', '-B', '-c', bootstrap]))
commands.append(('test_model_selection_contract', [str(python), '-I', '-S', '-B', 'backend/test_model_selection_contract.py']))
legacy = ("import sys;from pathlib import Path;sys.path[:0]=[str(Path.cwd()/'backend'),"
          "str(Path.cwd()/'backend/.venv/Lib/site-packages')];import test_sql_agent_chat_contract;"
          "from contextlib import nullcontext;from app.sql_agent import agent;"
          "agent.provider_call=lambda *a,**k:nullcontext();import runpy;"
          "runpy.run_path('backend/test_sql_agent.py',run_name='__main__')")
commands.append(('test_sql_agent', [str(python), '-I', '-S', '-B', '-c', legacy]))
commands.append(('test_crm_dispatch_contract', [str(python), '-I', '-S', '-B', 'backend/test_crm_dispatch_contract.py']))
commands.append(('test_crm_semantics_contract', [str(python), '-I', '-S', '-B', 'backend/test_crm_semantics_contract.py']))
commands.append(('test_crm_context_contract', [str(python), '-I', '-S', '-B', 'backend/test_crm_context_contract.py']))
router_checks = ("import sys,runpy;from pathlib import Path;from unittest.mock import patch;"
    "sys.path[:0]=[str(Path.cwd()/'backend'),str(Path.cwd()/'backend/.venv/Lib/site-packages')];"
    "import test_sql_agent_chat_contract;from app.core.config import Settings;"
    "synthetic=Settings(_env_file=None,_env_prefix='ISOLATED_ROUTER_FIXTURE_');"
    "fixture=patch('app.services.company_360.get_settings',return_value=synthetic);fixture.start();"
    "runpy.run_path('backend/test_router_fixes.py',run_name='__main__')")
commands.append(('test_router_fixes', [str(python), '-I', '-S', '-B', '-c', router_checks]))
failed = False
records = []
for name, command in commands:
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, timeout=45)
        content = result.stdout + result.stderr
        code = result.returncode
    except subprocess.TimeoutExpired as exc:
        content = (exc.stdout or b'') + (exc.stderr or b'') + b'\nTIMEOUT 45s\n'
        code = 124
    (output / (name + '.log')).write_bytes(content)
    records.append({'name': name, 'command': command, 'exit_code': code})
    failed |= code != 0
    print(name, 'exit=' + str(code), flush=True)
    sys.stdout.flush()
    sys.stdout.buffer.write(content[-1400:])
    sys.stdout.buffer.flush()
(output / 'commands.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
print('EVIDENCE=' + str(output), flush=True)
raise SystemExit(int(failed))
