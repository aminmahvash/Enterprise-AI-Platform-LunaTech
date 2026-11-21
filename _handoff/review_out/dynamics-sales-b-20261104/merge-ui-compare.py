import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent
evidence = root / 'merge-ui-offline'
results = json.loads((evidence / 'results.json').read_text(encoding='utf-8-sig'))
known = set(re.findall(r'^\| \x60([^\x60]+)\x60 \|', (root / 'ui-redesign-failures.md').read_text(encoding='utf-8-sig'), re.M))
assert len(known) == 18
totals = dict(collected=0, passed=0, failed=0, skipped=0)
fix_totals = dict(totals)
all_failed = {}
incomplete = []
completed_modules = set()
for row in results:
    file = Path(row['file']).stem
    log = (evidence / file / 'run.log').read_text(encoding='utf-8-sig')
    guard = row['guard']
    current_failed = {}
    if guard:
        blocks = re.split(r'(?m)^={20,}\s*$', log)
        for block in blocks:
            match = re.search(r'(?m)^(FAIL|ERROR): (test_\w+) \(([^)]+)\)', block)
            if not match:
                continue
            kind, method, qualified = match.groups()
            qualified = qualified.removeprefix('__main__.')
            cls = qualified.split('.')[-2]
            name = '.'.join([file, cls, method])
            detail = re.split(r'(?m)^-{20,}\s*$', block, maxsplit=1)[-1].strip()
            why = [line for line in detail.splitlines() if re.match(r'^(?:[\w.]+(?:Error|Exception)|AssertionError):', line)]
            item = current_failed.setdefault(name, {'type': kind, 'cause': why[-1] if why else 'See file log'})
            if kind == 'ERROR':
                item['type'] = kind
        if file == 'test_fix_verification':
            section = ''
            checks = []
            sections = {'EXTRACTION TESTS:': 'extraction', 'DISAMBIGUATION TESTS (mock data):': 'disambiguation',
                        'RESOLVE_ENTITY TESTS (mock service):': 'resolve_entity'}
            for line in log.splitlines():
                if line.strip() in sections:
                    section = sections[line.strip()]
                item = re.fullmatch(r'  \[(PASS|FAIL)\] (.+?) -> expected=(.+)', line)
                if item:
                    checks.append(item)
                    if item[1] == 'FAIL':
                        current_failed[f'{file}.{section}[{item[2]}]'] = {'type': 'FAIL', 'cause': 'expected=' + item[3]}
            count = len(checks)
        else:
            count = guard['tests']
        if count and not guard['denied']:
            completed_modules.add(file)
        if not count or guard['denied'] or (row['exit'] != 0 and not current_failed):
            incomplete.append({'file': file, 'exit': row['exit'], 'guard': guard})
        measured = dict(collected=count, passed=count - len(current_failed) - guard['skipped'],
                        failed=len(current_failed), skipped=guard['skipped'])
        for key, value in measured.items():
            totals[key] += value
            if file.startswith('test_fix_'):
                fix_totals[key] += value
    else:
        incomplete.append({'file': file, 'exit': row['exit'], 'guard': None})
    all_failed.update(current_failed)

disappeared = sorted(name for name in known - all_failed.keys() if name.split('.')[0] in completed_modules)
summary = dict(files=len(results), total=totals, fix=fix_totals, failed=all_failed,
               new=sorted(all_failed.keys() - known), recovered=disappeared, incomplete=incomplete)
(evidence / 'comparison.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps(summary, ensure_ascii=False, indent=2))
