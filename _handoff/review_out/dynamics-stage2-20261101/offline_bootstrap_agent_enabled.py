import sys,os,pathlib,json,runpy,unittest,atexit,types
root=pathlib.Path(sys.argv[1]).resolve(); target=sys.argv[2]; out=pathlib.Path(sys.argv[3]).resolve()
os.environ.clear()
os.environ.update(SYSTEMROOT=r'C:\Windows',WINDIR=r'C:\Windows',TEMP=str(out),TMP=str(out),PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',PHASE3_MATRIX_JSON=str(out/'matrix.json'),DATA_DIR=str(out/'synthetic-data'),UPLOAD_DIR=str(out/'synthetic-upload'),VECTOR_STORE_PATH=str(out/'synthetic-vector'),SQL_HOST='offline-disabled.invalid',SQL_DATABASE='OFFLINE_MOCK_DB',SQL_AGENT_ENABLED='true')
sys.path[:0]=[str(root/'backend'),str(root),r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\.venv\Lib\site-packages']
sys.dont_write_bytecode=True
sys.stdout.reconfigure(encoding='utf-8');sys.stderr.reconfigure(encoding='utf-8')
state={'denied':{},'async_control_socket_events':0,'tests':0,'failures':0,'errors':0,'skipped':0}
roots=[pathlib.Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech').resolve(),pathlib.Path(r'C:\Lunatech\lunatech_baseline').resolve()]
def deny(kind):
 state['denied'][kind]=state['denied'].get(kind,0)+1
 raise RuntimeError('REVIEW_GUARD_DENIED_'+kind)
def control_pair():
 f=sys._getframe()
 while f:
  if f.f_code.co_name=='_fallback_socketpair' and f.f_globals.get('__name__')=='socket':return True
  f=f.f_back
 return False
def guard(event,args):
 if event in ('socket.connect','socket.bind','socket.getaddrinfo','socket.gethostbyname','socket.sendto'):
  if event in ('socket.connect','socket.bind') and control_pair():state['async_control_socket_events']+=1;return
  deny('network')
 if event in ('subprocess.Popen','os.system'):deny('process')
 if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)):
  p=pathlib.Path(os.fsdecode(args[0])).resolve(); mode=args[1];flags=args[2]
  if any(x.lower().startswith('.env') for x in p.parts) or p.suffix.lower()=='.bin':deny('secret_file')
  write=(isinstance(mode,str) and any(x in mode for x in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
  if write and not p.is_relative_to(out):deny('write_outside_output')
  if not write and any(p.is_relative_to(r/'data') or p.is_relative_to(r/'storage') for r in roots):deny('runtime_data')
sys.addaudithook(guard)
import pydantic_settings.sources
pydantic_settings.sources.DotEnvSettingsSource._load_env_vars=lambda self:{}
import dotenv
dotenv.dotenv_values=lambda *a,**k:{}
import pyodbc
pyodbc.connect=lambda *a,**k:deny('sql')
orig_stop=unittest.TextTestResult.stopTestRun
def stop(self):
 state.update(tests=self.testsRun,failures=len(self.failures),errors=len(self.errors),skipped=len(self.skipped));return orig_stop(self)
unittest.TextTestResult.stopTestRun=stop
atexit.register(lambda:print('REVIEW_GUARD_RESULT '+json.dumps(state)))
os.chdir(root)
sys.argv=[str(root/target)]
print('REVIEW_TARGET '+target+' ROOT '+str(root))
if not (root/target).is_file():print('NOT_AVAILABLE_AT_REVISION');raise SystemExit(2)
runpy.run_path(str(root/target),run_name='__main__')
