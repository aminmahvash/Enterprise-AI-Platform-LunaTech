"""Natural latest/count limits must survive all existing entry points."""
import unittest
import test_sql_agent_owner_open as old
from app.sql_agent.semantic_request import parse_request


class LatestLanguage(unittest.TestCase):
    setUp=old.OwnerOpen.setUp
    ask=old.OwnerOpen.ask
    execute=old.OwnerOpen.execute

    def test_singular_last_ticket_is_one_record_not_default_list(self):
        for q in ('تیکت آخر','تیکت آخر را نشان بده','آخرین تیکت'):
            for stream in (False,True):
                with self.subTest(question=q,stream=stream):
                    self.calls.clear()
                    result,answer,terminal=self.ask(stream,q)
                    self.assertEqual(result['meta']['status'],'done',result)
                    self.assertEqual(len(result['table']['rows']),1)
                    self.assertEqual(len(self.calls),1)
                    self.assertIn('TOP 1 ',self.calls[0][0])
                    self.provider.assert_not_called();self.agent.answer.assert_not_called()

    def test_generic_contract_preserves_prefix_numbers_and_singular_latest(self):
        for q,n in (('۳ مخاطب آخر',3),('آخرین مخاطب',1),('۱۰ سرنخ آخر',10),
                    ('فهرست ۵ فرصت',5),('آخرین تیکت باز',1)):
            with self.subTest(question=q):
                request=parse_request(q,self.current_snapshot)
                self.assertEqual(request.issue,'',request)
                self.assertEqual(request.operation,'list')
                self.assertEqual(request.limit,n)

    def test_mixed_count_and_latest_does_not_apply_list_limit_to_count_query(self):
        request=parse_request('تعداد و آخرین تیکت را بگو',self.current_snapshot)
        self.assertEqual(request.issue,'')
        self.assertEqual(request.operation,'count')
        self.assertIsNone(request.limit)
        self.assertEqual(request.order_column,'CreatedOn')


if __name__=='__main__':unittest.main()
