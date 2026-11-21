import concurrent.futures
import json
from pathlib import Path
import re
import subprocess
import sys

root = Path.cwd() / 'baseline-636c6b4'
evidence = root.parent.parent
previous = evidence / 'full-regression-final-fixes' / 'results.json'
targets = [row['file'] for row in json.loads(previous.read_text(encoding='utf-8-sig'))]
targets += ['test_fix_g_offline.py', 'test_fix_h_offline.py', 'test_fix_errors_item2.py',
            'test_fix_h_golden.py', 'test_ui_info.py']
if len(sys.argv) > 1:
    targets = sys.argv[1:]
python = r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Scripts\python.exe'
bootstrap = evidence.parent / 'dynamics-stage2-20261101' / 'offline_bootstrap_agent_enabled.py'
out = evidence / 'ui-redesign-baseline'
out.mkdir(exist_ok=True)

def run(target):
    destination = out / Path(target).stem
    destination.mkdir(exist_ok=True)
    command = [python, '-I', '-S', '-B', str(bootstrap), str(root), 'backend/' + target, str(destination)]
    with (destination / 'run.log').open('wb') as log:
        result = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT, timeout=130)
    lines = (destination / 'run.log').read_text(encoding='utf-8', errors='replace').splitlines()
    guard = next((json.loads(line.split(' ', 1)[1]) for line in reversed(lines)
                  if line.startswith('REVIEW_GUARD_RESULT ')), {})
    return dict(file=target, command=command, exit=result.returncode, guard=guard)

with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    results = list(pool.map(run, targets))
(out / ('results.json' if len(sys.argv) == 1 else 'retry.json')).write_text(json.dumps(results, indent=2), encoding='utf-8')
for row in results:
    print(row['file'], row['exit'], row['guard'], flush=True)
for field in ['tests', 'failures', 'errors', 'skipped']:
    print(field, sum(row['guard'].get(field, 0) for row in results))

