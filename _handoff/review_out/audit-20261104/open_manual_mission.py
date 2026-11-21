"""Open a new manual-stabilization acceptance mission in the shared B ledger (owner-approved in chat)."""
import json, os, pathlib, shutil, datetime

LEDGER = pathlib.Path('C:/Lunatech/review_out/dynamics-sales-b-20261104/acceptance-budget.json')
BACKUP = pathlib.Path('C:/Lunatech/review_out/audit-20261104/acceptance-budget.before-mission-20261105.json')
AUTH = 'owner-manual-stabilization-20261105'
ALLOWANCE = {'native_sql': 360, 'provider': 160, 'live_cycles': 3}
KINDS = ('native_sql', 'provider', 'live_cycles')

now = datetime.datetime.now(datetime.timezone.utc).isoformat()
if not BACKUP.exists():
    shutil.copy2(LEDGER, BACKUP)
state = json.loads(LEDGER.read_text(encoding='utf-8'))

old = state.get('active_mission') or {}
before = {k: state[k] for k in KINDS}
limits_before = dict(state['limits'])
print('counters before:', before, 'limits before:', limits_before)
print('exhausted dims:', [k for k in KINDS if before[k] >= limits_before[k]])

# Archive the finished mission, then start the new one from the current counters.
if old:
    old = dict(old)
    old['status'] = 'exhausted'
    old['ended_utc'] = now
    history = state.setdefault('missions_history', [])
    if not any(h.get('started_utc') == old.get('started_utc') for h in history):
        history.append(old)

state['active_mission'] = {
    'authorization': AUTH,
    'started_utc': now,
    'description': 'این مأموریت: کار دستی مالک روی پورت ۱۸۰۰۴ (تست دستی نسخه‌ی توسعه). '
                   'مجوز: مالک در گفت‌وگوی ۲۰۲۶-۱۱-۰۵ انتخاب کرد «مأموریت دستی جدید».',
    'start': dict(before),
    'allowance': dict(ALLOWANCE),
    'status': 'in_progress',
}
state['limits'] = {k: before[k] + ALLOWANCE[k] for k in KINDS}

tmp = LEDGER.with_suffix('.tmp')
tmp.write_text(json.dumps(state, indent=2), encoding='utf-8')
os.replace(tmp, LEDGER)

check = json.loads(LEDGER.read_text(encoding='utf-8'))
mission = check['active_mission']
expected = {k: mission['start'][k] + mission['allowance'][k] for k in KINDS}
print('mission:', mission['authorization'])
print('start:', mission['start'], 'allowance:', mission['allowance'])
print('limits now:', check['limits'], 'matches start+allowance:', check['limits'] == expected)
print('headroom:', {k: check['limits'][k] - check[k] for k in KINDS})
print('history count:', len(check.get('missions_history', [])), 'entries count:', len(check['entries']))
print('backup at:', str(BACKUP))
