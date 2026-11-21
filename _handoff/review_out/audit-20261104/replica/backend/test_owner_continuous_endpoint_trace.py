"""Owner ASGI trace fixture, isolated from the metadata/security fixture process.

The existing Panel fixture replaces the config dependency at import time;
load it before auth dependencies, as its canonical suite does.
"""
from test_panel_response_repairs import Panel
from pathlib import Path
import json
import unittest
from unittest.mock import patch
from app.sql_agent import trace
from app.sql_agent.owner_diagnostics import TraceSink

class EndpointTrace(Panel):
    def test_normal_sse_trace_links_templates_native_provider_and_state(self):
        sink=TraceSink(Path(self.folder.name)/'trace','synthetic-key',self.snapshot,'fixture-build',model='fixture-model')
        p=patch.object(trace,'_owner_sink',sink);p.start();self.addCleanup(p.stop)
        original_sql=self.executor.execute.side_effect;original_model=self.post.side_effect
        def sql(statement,params=None):
            trace.before_native_send();trace.native_send(statement,(params or [],));return original_sql(statement,params)
        def model(*a,**kw):
            trace.external_model_attempt('custom','fixture-model')
            result=original_model(*a,**kw);trace.provider_response('custom','fixture-model',200,1);return result
        self.executor.execute.side_effect=sql;self.post.side_effect=model
        for stream in (False,True):
            self.calls.clear();first=self.request('آخرین تیکت',stream);sid=first['session_id']
            result=self.request('اولی را توضیح بده',stream,sid)
            self.assertEqual(self.ids(first),self.ids(result));self.assertEqual(result['meta']['status'],'done')
            rows=[json.loads(s) for s in sink.path.read_text(encoding='utf-8').splitlines()]
            linked=[r for r in rows if r['trace_id']==result['meta']['trace_id']]
            finish=next(r for r in linked if r['event']=='request_finished')
            self.assertTrue(finish['context_after']['has_current']);self.assertEqual(finish['context_after']['current_index'],0)
            self.assertEqual(finish['external_model_attempts'],1)
            self.assertEqual(finish['native_sql_attempts'],sum(r['event']=='native_sql_send' for r in linked))
            self.assertTrue(any(r['event']=='provider_transport_completed' for r in linked))
            self.assertTrue(all('question_template' in r for r in linked if r['event']=='request_started'))
            wire=sink.path.read_text(encoding='utf-8')
            for value in ('ROW_TITLE_SENTINEL','CUSTOMER_SCOPE_SENTINEL','NOTE_UNTRUSTED_SENTINEL'):
                self.assertNotIn(value,wire)
            self.assertFalse(sink.failed)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite([EndpointTrace('test_normal_sse_trace_links_templates_native_provider_and_state')])

if __name__=='__main__':unittest.main()
