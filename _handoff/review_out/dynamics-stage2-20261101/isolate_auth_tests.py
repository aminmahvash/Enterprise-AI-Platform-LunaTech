from pathlib import Path
r=Path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech')
p=r/'backend/test_stage2_fixture_launcher.py';s=p.read_text(encoding='utf-8');start=s.index('class OriginHost(');end=s.index('\ndef load_tests',start);auth_class=s[start:end]
s=s[:start]+s[end:];s=s.replace('import test_local_auth_experience as auth\n','').replace('(StrictFixture,Readiness,OriginHost)','(StrictFixture,Readiness)');p.write_text(s,encoding='utf-8',newline='\n')
(r/'backend/test_stage2_auth.py').write_text('''"""Isolated in-process CSRF tests: no global golden HTTP blocker imported."""
import unittest
import test_local_auth_experience as auth
'''+auth_class+'''
def load_tests(loader,tests,pattern):
    return unittest.TestSuite(OriginHost(name) for name in OriginHost.__dict__ if name.startswith('test_'))
if __name__=='__main__':unittest.main()
''',encoding='utf-8',newline='\n')
