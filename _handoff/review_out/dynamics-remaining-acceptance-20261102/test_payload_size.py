"""Offline reconstruction only; print sizes, never the model payload."""
import json
import unittest
from test_panel_response_repairs import Panel

class PayloadSize(Panel):
    def test_final_payload_size(self):
        result = self.request('آخرین تیکت')
        self.assertEqual(result['meta']['status'], 'done')
        self.post.assert_called_once()
        payload = self.post.call_args.args[2]
        # Same JSON representation used by httpx json=; synthetic data only.
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        print('SYNTHETIC_PAYLOAD_SIZE ' + json.dumps(dict(
            method='offline fixture; canonical JSON characters and UTF-8 bytes, not tokens',
            message_count=len(payload['messages']),
            system_characters=sum(len(m['content']) for m in payload['messages'] if m['role']=='system'),
            user_characters=sum(len(m['content']) for m in payload['messages'] if m['role']=='user'),
            serialized_characters=len(body), serialized_utf8_bytes=len(body.encode('utf-8')))))

def load_tests(loader, tests, pattern):
    return unittest.TestSuite([PayloadSize('test_final_payload_size')])

if __name__ == '__main__':
    unittest.main()
