"""Cumulative B reservation, independent of runtime/enrollment ledgers."""
import json, pathlib, os, datetime, msvcrt
PATH=pathlib.Path(__file__).with_name('acceptance-budget.json')
def reserve(kind,stage):
 if kind not in ('native_sql','provider'):raise ValueError('INVALID_BUDGET_KIND')
 with PATH.with_suffix('.lock').open('a+b') as lock:
  if lock.tell()==0:lock.write(b'0');lock.flush()
  lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_LOCK,1)
  try:
   state=json.loads(PATH.read_text(encoding='utf-8'))
   if state[kind]>=state['limits'][kind]:raise PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')
   state[kind]+=1;state['entries'].append(dict(kind=kind,stage=stage,ordinal=state[kind],utc=datetime.datetime.now(datetime.timezone.utc).isoformat()))
   tmp=PATH.with_suffix('.tmp');tmp.write_text(json.dumps(state,indent=2),encoding='utf-8');os.replace(tmp,PATH)
  finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
