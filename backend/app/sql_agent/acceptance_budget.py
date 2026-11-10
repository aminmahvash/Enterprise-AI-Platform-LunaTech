"""Cumulative B reservation, independent of runtime/enrollment ledgers."""
import json, pathlib, os, datetime
_active_path=None

def activate_runtime(port,root):
 global _active_path
 marker=pathlib.Path(os.environ['LOCALAPPDATA'])/'LunaTech/sql-agent-acceptance-active.json' if os.environ.get('LOCALAPPDATA') else None
 if not marker or not marker.exists():
  if os.environ.get('LUNATECH_ACCEPTANCE_BUDGET'):raise PermissionError('ACCEPTANCE_MARKER_REQUIRED')
  return
 active=json.loads(marker.read_text(encoding='utf-8'))
 if active.get('status')=='closed':return
 if port not in active['allowed_ports'] or str(pathlib.Path(root).resolve()) not in [str(pathlib.Path(p).resolve()) for p in active['allowed_roots']]:
  raise PermissionError('ACCEPTANCE_RUNTIME_NOT_APPROVED')
 configured=os.environ.get('LUNATECH_ACCEPTANCE_BUDGET')
 if configured and pathlib.Path(configured).resolve()!=pathlib.Path(active['budget_path']).resolve():raise PermissionError('ACCEPTANCE_BUDGET_PATH_CHANGED')
 _active_path=active['budget_path']

def runtime_ledger_active():
 return _active_path is not None

def lock_file(handle,acquire):
 if os.name=='nt':
  import msvcrt
  msvcrt.locking(handle.fileno(),msvcrt.LK_LOCK if acquire else msvcrt.LK_UNLCK,1)
 else:
  import fcntl
  fcntl.flock(handle.fileno(),fcntl.LOCK_EX if acquire else fcntl.LOCK_UN)
def reserve(kind,stage,*,required=False):
 if _active_path is None:
  if required:raise PermissionError('ACCEPTANCE_MARKER_REQUIRED')
  return
 configured=os.environ.get("LUNATECH_ACCEPTANCE_BUDGET")
 marker=pathlib.Path(os.environ['LOCALAPPDATA'])/'LunaTech/sql-agent-acceptance-active.json' if os.environ.get('LOCALAPPDATA') else None
 if marker and marker.exists():
  active=json.loads(marker.read_text(encoding='utf-8'))
  if active.get('status')=='closed':
   if required:raise PermissionError('ACCEPTANCE_MARKER_REQUIRED')
   return
  if required and active.get('status')!='active':raise PermissionError('ACCEPTANCE_MARKER_REQUIRED')
  if required and pathlib.Path(active['budget_path']).resolve()!=pathlib.Path(_active_path).resolve():
   raise PermissionError('ACCEPTANCE_BUDGET_PATH_CHANGED')
  if configured and pathlib.Path(configured).resolve()!=pathlib.Path(active['budget_path']).resolve():raise PermissionError('ACCEPTANCE_BUDGET_PATH_CHANGED')
  configured=active['budget_path']
 elif required:raise PermissionError('ACCEPTANCE_MARKER_REQUIRED')
 if not configured:configured=_active_path
 PATH=pathlib.Path(configured)
 if not PATH.is_absolute():raise PermissionError("ACCEPTANCE_BUDGET_PATH_INVALID")
 if kind not in ('native_sql','provider'):raise ValueError('INVALID_BUDGET_KIND')
 with PATH.with_suffix('.lock').open('a+b') as lock:
  if lock.tell()==0:lock.write(b'0');lock.flush()
  lock.seek(0);lock_file(lock,True)
  try:
   state=json.loads(PATH.read_text(encoding='utf-8'))
   mission=state.get('active_mission')
   expected={'native_sql':360,'provider':160,'live_cycles':2}
   if mission:
    auth = mission.get('authorization')
    if auth == 'owner-manual-stabilization-20261105':
     if mission.get('allowance')!={'native_sql':360,'provider':160,'live_cycles':3}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth in ('owner-stage-c-20261105', 'owner-stage-c-live-20261105'):
     if mission.get('allowance')!={'native_sql':150,'provider':100,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'owner-multi-provider-chain-20261105':
     if mission.get('allowance')!={'native_sql':120,'provider':150,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'owner-fixes-20261106':
     if mission.get('allowance')!={'native_sql':80,'provider':100,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'final-fixes-20261106':
     if mission.get('allowance')!={'native_sql':60,'provider':70,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'unblock-20261106':
     if mission.get('allowance')!={'native_sql':25,'provider':25,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'suite-20261107':
     if mission.get('allowance')!={'native_sql':500,'provider':450,'live_cycles':3}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'fix-20261107':
     if mission.get('allowance')!={'native_sql':250,'provider':250,'live_cycles':2}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'fix-20261107c':
     if mission.get('allowance')!={'native_sql':80,'provider':80,'live_cycles':1}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'fix-20261107d':
     if mission.get('allowance')!={'native_sql':150,'provider':200,'live_cycles':2}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    elif auth == 'demo-20261111':
     if mission.get('allowance')!={'native_sql':20000,'provider':10000,'live_cycles':2}:
      raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    else:
     raise PermissionError('ACCEPTANCE_MISSION_INVALID')
    expected={k:mission['start'][k]+v for k,v in mission['allowance'].items()}
   if state['limits']!=expected:raise PermissionError('ACCEPTANCE_LIMITS_CHANGED')
   if kind=='native_sql' and stage in ('preflight_probe','preflight_exempt'):
    state['entries'].append(dict(kind=kind,stage=stage,exempt=True,utc=datetime.datetime.now(datetime.timezone.utc).isoformat()))
    tmp=PATH.with_suffix('.tmp');tmp.write_text(json.dumps(state,indent=2),encoding='utf-8');os.replace(tmp,PATH)
    return
   if state[kind]>=state['limits'][kind]:raise PermissionError('ACCEPTANCE_BUDGET_EXHAUSTED')
   state[kind]+=1;state['entries'].append(dict(kind=kind,stage=stage,ordinal=state[kind],utc=datetime.datetime.now(datetime.timezone.utc).isoformat()))
   tmp=PATH.with_suffix('.tmp');tmp.write_text(json.dumps(state,indent=2),encoding='utf-8');os.replace(tmp,PATH)
  finally:lock.seek(0);lock_file(lock,False)