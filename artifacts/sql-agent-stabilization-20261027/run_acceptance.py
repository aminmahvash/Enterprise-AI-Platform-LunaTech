"""Bounded replay of the existing offline suite; no application startup."""
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
assert len(sys.argv) > 1 and re.fullmatch(r'[a-z0-9_-]+', sys.argv[1])
OUT = Path(__file__).resolve().parent / sys.argv[1]
OUT.mkdir(exist_ok=True)
REPORTS = Path(r'C:\LunatechBackup\checkpoint-20261022-120510\reports')
records = json.loads((REPORTS / 'executed-backend-commands.json').read_text(encoding='utf-8'))
assert len(records) == 20
source = ast.parse((ROOT / 'backend/test_sql_executor_diagnostics.py').read_text(encoding='utf-8'))
probe = next(n for n in ast.walk(source) if isinstance(n, ast.FunctionDef)
             and n.name == 'test_import_has_no_cycle_or_eager_agent_dependency')
probe_code = next(n.value.value for n in probe.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'code' for t in n.targets))
assert 'socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny' in probe_code
assert "assert 'pyodbc' not in sys.modules" in probe_code

CHILD_GUARD = '''import sys,os,pathlib
_offline_root=pathlib.Path(__ROOT__).resolve()
def _child_guard(event,args):
 if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.gethostbyname','socket.sendto','subprocess.Popen','os.system'):
  raise AssertionError('Offline import probe network/process denied')
 if event=='open':
  path,mode,flags=args
  if isinstance(path,(str,bytes,os.PathLike)):
   p=pathlib.Path(os.fsdecode(path)).resolve()
   if any(x.lower().startswith('.env') for x in p.parts):raise AssertionError('Offline child secrets denied')
   if p.is_relative_to(_offline_root):
    if any(x.lower() in ('data','artifacts') for x in p.relative_to(_offline_root).parts):raise AssertionError('Offline child private files denied')
    if (isinstance(mode,str) and any(x in mode for x in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)):
     raise AssertionError('Offline child repository write denied')
sys.addaudithook(_child_guard)
_checks=[('socket.connect',(None,('192.0.2.1',443))),('socket.bind',(None,('127.0.0.1',1))),
 ('socket.getaddrinfo',('offline.invalid',443,0,0,0)),('socket.sendto',(None,('192.0.2.1',1))),
 ('subprocess.Popen',(None,'unapproved',None,None)),('open',(str(_offline_root/'__guard_write_probe__'),'w',0)),
 ('open',(str(_offline_root/'.env'),'r',0))]
for _event,_args in _checks:
 try:sys.audit(_event,*_args)
 except AssertionError:pass
 else:raise AssertionError('Offline child guard self-check failed')
print('OFFLINE_CHILD_GUARD_OK checks=7')
'''.replace('__ROOT__', repr(str(ROOT)))

PARENT_GUARD = '''import sys,os,pathlib,subprocess,atexit,json
_guard_root=pathlib.Path(__ROOT__).resolve()
_probe_code=__PROBE__
_child_guard=__CHILD__
_original_popen=subprocess.Popen
_state={'allowed_control_socket_events':0,'denied_network_events':0,'approved_child_spawns':0,'child_guard_verified':False,
        'cases_passed':0,'cases_run':0,'failures':0,'errors':0,'skip':0,'expected_failures':0,'subtests':0,'subtest_failures':0,'subtest_errors':0}
_probe_argv=[sys.executable,'-I','-S','-B','-c',_probe_code]
_wrapped_argv=_probe_argv[:5]+[_child_guard+_probe_code]
_wrapped_command=subprocess.list2cmdline(_wrapped_argv)
def _control_socket_pair(args):
 states=[getattr(sys.modules.get(name),'_pipe',None) for name in ('test_model_selection_contract','__main__')]
 if not any(getattr(s,'active',False) for s in states):return False
 if len(args)<2 or not isinstance(args[1],tuple) or args[1][0] not in ('127.0.0.1','::1'):return False
 fallback=getattr(sys.modules.get('socket'),'_fallback_socketpair',None)
 code=getattr(fallback,'__code__',None);frame=sys._getframe()
 while frame:
  if code is not None and frame.f_code is code:return True
  frame=frame.f_back
 return False
def _permitted_spawn(executable,argv):
 if executable not in (None,sys.executable):return False
 return argv==_wrapped_command if isinstance(argv,str) else isinstance(argv,(list,tuple)) and list(argv)==_wrapped_argv
def _parent_guard(event,args):
 if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.gethostbyname','socket.sendto'):
  if event in ('socket.connect','socket.bind') and _control_socket_pair(args):
   _state['allowed_control_socket_events']+=1;return
  _state['denied_network_events']+=1
  raise AssertionError('Offline service network denied')
 if event=='subprocess.Popen' and not _permitted_spawn(args[0],args[1]):raise AssertionError('Unapproved offline process denied')
 if event=='os.system':raise AssertionError('Offline shell denied')
sys.addaudithook(_parent_guard)
class _GuardedPopen(_original_popen):
 def __init__(self,argv,*args,**kwargs):
  if (not isinstance(argv,(list,tuple)) or list(argv)!=_probe_argv or kwargs.get('shell')
      or kwargs.get('executable') not in (None,sys.executable) or kwargs.get('env') is not None
      or kwargs.get('cwd') not in (None,str(_guard_root),_guard_root) or _state['approved_child_spawns']):
   raise AssertionError('Only the exact reviewed offline import probe is permitted')
  _state['approved_child_spawns']+=1
  super().__init__(_wrapped_argv,*args,**kwargs)
 def communicate(self,*a,**k):
  output,error=super().communicate(*a,**k)
  observed=output.encode() if isinstance(output,str) else (output or b'')
  _state['child_guard_verified']=(b'OFFLINE_CHILD_GUARD_OK checks=7' in observed and b'IMPORT_OK' in observed)
  return output,error
subprocess.Popen=_GuardedPopen
# Reporting only: delegate unittest's original result methods unchanged.
import unittest
_success=unittest.TextTestResult.addSuccess
_subtest=unittest.TextTestResult.addSubTest
_stop=unittest.TextTestResult.stopTestRun
def _add_success(self,test):
 _state['cases_passed']+=1
 return _success(self,test)
def _add_subtest(self,test,subtest,err):
 _state['subtests']+=1
 if err is not None:
  _state['subtest_failures' if issubclass(err[0],test.failureException) else 'subtest_errors']+=1
 return _subtest(self,test,subtest,err)
def _stop_run(self):
 _state.update(cases_run=self.testsRun,failures=len(self.failures),errors=len(self.errors),skip=len(self.skipped),expected_failures=len(self.expectedFailures))
 return _stop(self)
unittest.TextTestResult.addSuccess=_add_success
unittest.TextTestResult.addSubTest=_add_subtest
unittest.TextTestResult.stopTestRun=_stop_run
atexit.register(lambda:print('OFFLINE_RUN_RESULT '+json.dumps(_state)))
'''.replace('__ROOT__', repr(str(ROOT))).replace('__PROBE__', repr(probe_code)).replace('__CHILD__', repr(CHILD_GUARD))

base = next(r for r in records if r['file'] == 'test_incident_customer_count_contract.py')
extra = dict(base, file='test_sql_agent_grouping_contract.py', argv=list(base['argv']))
extra['argv'][-1] = extra['argv'][-1].replace(base['file'], extra['file'])
records.append(extra)
for filename in ('test_local_pilot_read_projection.py', 'test_incident_status_templates.py', 'test_crm_general_contract.py', 'test_sql_limited_acceptance.py', 'test_sql_agent_stabilization_intents.py', 'test_sql_agent_stabilization_constraints.py', 'test_sql_agent_stabilization_dates.py', 'test_sql_agent_response_processing_contract.py', 'test_sql_agent_finding_a.py', 'test_sql_agent_finding_b.py', 'test_sql_agent_finding_c.py', 'test_sql_agent_finding_d.py', 'test_sql_agent_finding_e.py', 'test_sql_agent_payload_boundary.py', 'test_sql_agent_account_only_contract.py', 'test_sql_agent_missing_record_scope.py', 'test_sql_agent_status_label_resolution.py', 'test_sql_agent_pilot_required_round.py'):
    new = dict(base, file=filename, argv=list(base['argv']))
    new['argv'][-1] = new['argv'][-1].replace(base['file'], filename)
    records.append(new)
filename = 'test_sql_agent_json_validation_retry.py'
new = dict(base, file=filename, argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], filename)
records.append(new)
filename = 'test_sql_agent_status_participle.py'
new = dict(base, file=filename, argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], filename)
records.append(new)
filename = 'test_sql_agent_policy_history.py'
new = dict(base, file=filename, argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], filename)
records.append(new)
filename = 'test_cancel_contract.py'
new = dict(base, file='test_sql_agent_owner_scope.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_owner_amount.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_owner_open.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_owner_company.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file=filename, argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], filename)
records.append(new)
selection = sys.argv[2:]
new = dict(base, file='test_sql_agent_local_name_filters.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_latest_language.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_prepared_display.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_catalog_questions.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_local_public_prompt.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_local_owner_session.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
new = dict(base, file='test_sql_agent_owner_final_contract.py', argv=list(base['argv']))
new['argv'][-1] = new['argv'][-1].replace(base['file'], new['file'])
records.append(new)
for filename in ('test_sql_agent_role_continuation.py','test_sql_agent_owner_model_choices.py','test_sql_agent_linked_leads.py','test_owner_general_chat.py','test_conversation_continuity.py'):
    new=dict(base,file=filename,argv=list(base['argv']))
    new['argv'][-1]=new['argv'][-1].replace(base['file'],filename)
    records.append(new)
if selection:
    assert set(selection) <= {r['file'] for r in records}
    records = [r for r in records if r['file'] in selection]
keep = {'SYSTEMROOT', 'WINDIR', 'PATH', 'PATHEXT', 'COMSPEC', 'TEMP', 'TMP', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA'}
env = {k: v for k, v in os.environ.items() if k.upper() in keep}
env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8')
results = []
for rec in records:
    argv = list(rec['argv'])
    assert argv[:5] == [str(ROOT / 'backend/.venv/Scripts/python.exe'), '-I', '-S', '-B', '-c']
    assert rec['timeout_seconds'] == 60
    assert 'sys.addaudithook(guard)' in argv[-1] and 'repository write blocked' in argv[-1]
    ast.parse(argv[-1])
    argv[-1] = PARENT_GUARD + argv[-1]
    start = time.monotonic()
    try:
        p = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=60)
        log, exit_code = p.stdout + '\n' + p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        log, exit_code = 'Offline command reached its 60-second deadline.', 124
    (OUT / (rec['file'] + '.log')).write_text(log, encoding='utf-8')
    markers = re.findall(r'^OFFLINE_RUN_RESULT (.+)$', log, re.M)
    measured = json.loads(markers[-1]) if markers else {}
    guard_ok = bool(markers)
    if rec['file'] == 'test_sql_executor_diagnostics.py':
        guard_ok = guard_ok and measured.get('approved_child_spawns') == 1 and measured.get('child_guard_verified') is True
    result = dict(file=rec['file'], argv=argv, cwd=str(ROOT), timeout_seconds=60,
                  exit_code=exit_code, guard_ok=guard_ok, seconds=round(time.monotonic()-start,3),
                  manual_pass_lines=len(re.findall(r'^PASS\b',log,re.M)), **measured)
    results.append(result)
    filename = 'selected-results.json' if selection else 'acceptance-results.json'
    (OUT / filename).write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('argv','cwd')}, ensure_ascii=False),flush=True)
print('TOTAL',json.dumps(dict(commands=len(results),exit_zero=sum(r['exit_code']==0 for r in results),
      cases_run=sum(r.get('cases_run',0) for r in results),cases_passed=sum(r.get('cases_passed',0) for r in results),
      failures=sum(r.get('failures',0) for r in results),errors=sum(r.get('errors',0) for r in results),
      skip=sum(r.get('skip',0) for r in results),subtests=sum(r.get('subtests',0) for r in results))),flush=True)
raise SystemExit(0 if all(r['exit_code']==0 and r['guard_ok'] for r in results) else 1)
