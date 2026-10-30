"""Small reproductions of owner-runtime failures observed over real HTTP."""
import test_shared_conversational_agent as shared
import unittest
from app.providers.base import ModelServiceError


class LiveRepairs(shared.SharedAgent):
    def test_json_mode_provider_requirement_is_met_before_internal_read(self):
        original=self.post.side_effect
        def constrained(url,headers,payload,**kw):
            if ((payload.get('response_format') or {}).get('type')=='json_object' and
                    'json' not in ' '.join(m['content'] for m in payload['messages']).lower()):
                raise ModelServiceError('OPENAI_REQUEST_FAILED','Synthetic protocol rejection',400)
            return original(url,headers,payload,**kw)
        self.post.side_effect=constrained
        for stream in (False,True):
            result,_=self.natural_turn('تیکت‌های باز را لیست کن',stream)
            self.assertEqual(result['meta']['status'],'done',result['meta'])
            self.assertTrue(self.ids(result))


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(LiveRepairs(name) for name in LiveRepairs.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
