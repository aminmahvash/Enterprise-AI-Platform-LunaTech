import runpy,unittest,sys
n=runpy.run_path(r'C:\Lunatech\Enterprise-AI-Platform-LunaTech\backend\test_stage2_owner_tools.py',run_name='stage2_cases')
c=n['OwnerTools']
s=unittest.TestSuite(c(k) for k in c.__dict__ if k.startswith('test_') and k!='test_state_codes_are_read_from_tenant_metadata')
r=unittest.TextTestRunner(verbosity=1).run(s)
sys.exit(0 if r.wasSuccessful() else 1)
