"""CRM continuity acceptance, actual service and synthetic SQL boundary."""
import unittest
from test_incident_natural_catalog import NaturalIncident, ROW_ID
from app.sql_agent.executor import ExecutionResult


class SalesContextContinuity(NaturalIncident):
    def test_required_chain_keeps_second_and_original_scope(self):
        for stream in (False, True):
            first,_=self.natural_turn('تیکت‌های باز را لیست کن',stream)
            ids=self.ids(first);sid=first['session_id']
            for q,index in [('اولی را توضیح بده',0),('دومی را توضیح بده',1),
                    ('برای حلش چه کنم و چه جواب بدهم؟',1),('دومی را خلاصه کن',1)]:
                r,_=self.natural_turn(q,stream,sid)
                self.assertEqual(r['meta']['status'],'done',r)
                self.assertEqual(self.ids(r),[ids[index]])
            r,_=self.natural_turn('براساس اولویت مرتب کن',stream,sid)
            self.assertEqual(r['meta']['status'],'done',r)
            self.assertEqual(self.ids(r),['00000000-0000-0000-0000-000000000702',ROW_ID,'00000000-0000-0000-0000-000000000703'])
            self.assertTrue(all(row['StateCode']==0 for row in r['table']['rows']))

    def test_public_and_error_preserve_list_and_current_record(self):
        for stream in (False, True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id'];ids=self.ids(first)
            self.natural_turn('اولی را توضیح بده',stream,sid)
            self.turn('داینامیکس را توضیح بده',stream,sid)
            self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(False,[],[],False,'SYNTHETIC_FAILURE',1)
            failed,_=self.turn('تیکتهای باز',stream,sid)
            self.assertNotEqual(failed['meta']['status'],'done')
            second,_=self.natural_turn('دومی را خلاصه کن',stream,sid)
            self.assertEqual(self.ids(second),[ids[1]],second)

    def test_successful_empty_list_replaces_nonempty_reference(self):
        for stream in (False, True):
            first,_=self.natural_turn('تیکتهای باز',stream);sid=first['session_id']
            self.executor.execute.side_effect=lambda *a,**k:ExecutionResult(True,['IncidentId'],[],False,'',1)
            empty,_=self.turn('تیکتهای باز',stream,sid)
            self.assertEqual(empty['meta']['status'],'done',empty)
            state=self.service.session_store.get_conversation_context(sid)['dialogue_v1']
            self.assertEqual(state['row_reference']['row_ids'],[])
            self.executor.execute.reset_mock()
            r,_=self.turn('دومی را توضیح بده',stream,sid)
            self.assertNotEqual(r['meta']['status'],'done');self.executor.execute.assert_not_called()


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(SalesContextContinuity(name) for name in SalesContextContinuity.__dict__ if name.startswith('test_'))


if __name__=='__main__':unittest.main()
