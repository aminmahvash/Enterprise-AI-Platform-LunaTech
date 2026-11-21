"""Isolated mock-panel integration; no .env, SQL Server or LLM connection."""
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT/'.venv/Lib/site-packages')]


class LocalPanelContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.sql_agent.mock_pilot import create_mock_app
        cls.app=create_mock_app()
        from fastapi.testclient import TestClient
        async def loopback_transport(scope,receive,send):
            if scope['type']=='http':
                scope={**scope,'client':('127.0.0.1',50000)}
            await cls.app(scope,receive,send)
        cls.client_context=TestClient(loopback_transport,base_url='http://127.0.0.1:18000',
            headers={'Origin':'http://127.0.0.1:18000'})
        cls.client=cls.client_context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None,None,None)

    def ask(self,question,stream=False,session=None):
        payload={'question':question,'provider_mode':'local','model':'sql-pilot-mock','date_filter':'all'}
        if session:payload['session_id']=session
        response=self.client.post('/api/chat/stream' if stream else '/api/chat',json=payload)
        self.assertEqual(response.status_code,200,response.text)
        if not stream:return response.json()
        events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        self.assertTrue(any(e.get('type')=='done' for e in events))
        result=next(e for e in events if e.get('type')=='meta')
        result['answer']=''.join(e.get('content','') for e in events if e.get('type') in ('chunk','token'))
        return result

    def test_real_wrappers_validator_and_synthetic_executor(self):
        cases=[('تعداد مشتریان سازمانی را بشمار',3),('تعداد کل اشخاص را بشمار',2),
               ('تیکت‌ها را با وضعیت و اولویت لیست کن',3),('سرنخ‌های باز را لیست کن',2)]
        for stream in (False,True):
            for question,expected in cases:
                with self.subTest(stream=stream,question=question):
                    result=self.ask(question,stream)
                    self.assertEqual(result['meta']['status'],'done')
                    self.assertTrue(result['meta']['mock_mode'])
                    self.assertIn('مصنوعی',result['answer'])
                    self.assertTrue(result['session_id'])
                    if 'تعداد' in question:self.assertEqual(result['table']['rows'],[{'n':expected}])
                    else:self.assertEqual(len(result['table']['rows']),expected)
        self.assertEqual(self.app.state.forbidden_attempts['database'],0)

    def test_empty_zero_null_and_execution_error(self):
        for stream in (False,True):
            self.assertEqual(self.ask('نتیجه خالی',stream)['meta']['row_count'],0)
            zero=self.ask('مقدار صفر',stream)
            self.assertEqual(zero['table']['rows'],[{'n':0}])
            null=self.ask('مقدار NULL',stream)
            self.assertEqual(null['table']['rows'],[{'value':None}])
            failed=self.ask('خطای اجرا',stream)
            self.assertEqual(failed['meta']['status'],'execution_failed')
            self.assertIsNone(failed['table'])

    def test_write_rejection_happens_before_executor(self):
        before=self.app.state.synthetic_executor.executions
        for stream in (False,True):
            result=self.ask('حذف مشتریان',stream)
            self.assertEqual(result['meta']['status'],'validation_rejected')
        self.assertEqual(self.app.state.synthetic_executor.executions,before)

    def test_panel_descriptor_session_and_proxy_boundary(self):
        self.assertEqual(self.client.get('/').status_code,200)
        info=self.client.get('/api/local-pilot').json()
        self.assertTrue(info['mock_mode'])
        self.assertFalse(info['real_database_connected'])
        self.assertEqual(self.client.get('/api/files').json(),{'files':[]})
        first=self.ask('تعداد کل اشخاص را بشمار')
        second=self.ask('تعداد مشتریان سازمانی را بشمار',session=first['session_id'])
        self.assertEqual(first['session_id'],second['session_id'])
        self.assertEqual(self.client.get('/api/local-pilot',headers={'X-Forwarded-For':'127.0.0.1'}).status_code,403)
        self.assertEqual(self.client.get('/api/local-pilot',headers={'Host':'127.0.0.1'}).status_code,403)
        self.assertEqual(self.client.post('/api/chat',json={'question':'test'},headers={'Origin':'http://127.0.0.1'}).status_code,403)
        self.assertEqual(self.client.post('/api/chat',json={'question':'test','session_id':'00000000-0000-4000-8000-000000000000'}).status_code,404)

    def test_expiry_and_unknown_questions_do_not_fall_back_to_real_services(self):
        result=self.ask('سفارش‌های واقعی یک مشتری را بخوان')
        self.assertFalse(result['meta']['query_executed'])
        settings=self.app.state.synthetic_settings
        old=settings.pilot_allowlist_json
        try:
            settings.pilot_allowlist_json=json.dumps({'MOCK_OPERATOR:MOCK_ORGANIZATION':'2000-01-01T00:00:00Z'})
            self.assertEqual(self.client.post('/api/chat',json={'question':'test'}).status_code,403)
        finally:settings.pilot_allowlist_json=old
        self.assertEqual(self.app.state.forbidden_attempts['database'],0)


if __name__=='__main__':
    unittest.main(verbosity=2)
