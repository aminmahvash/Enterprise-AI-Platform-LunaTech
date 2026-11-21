"""Isolated in-process CSRF tests: no global golden HTTP blocker imported."""
import unittest
import test_local_auth_experience as auth
class OriginHost(auth.TestLocalAuthExperience):
    def test_invalid_origin_and_cross_alias_origin_are_rejected(self):
        for origin in ('http://evil.invalid','http://localhost:18001','http://127.0.0.1:18002'):
            response=self.client_127.post('/api/local-owner/bootstrap',json={'bootstrap':'SYNTHETIC_INVALID'},headers={'Origin':origin})
            self.assertEqual(response.status_code,403)
        response=self.client_local.post('/api/local-owner/bootstrap',json={'bootstrap':'SYNTHETIC_INVALID'},headers={'Origin':'http://127.0.0.1:18001'})
        self.assertEqual(response.status_code,403)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(OriginHost(name) for name in OriginHost.__dict__ if name.startswith('test_'))
if __name__=='__main__':unittest.main()
