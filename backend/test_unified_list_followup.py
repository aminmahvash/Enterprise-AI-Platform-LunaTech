from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.bound_engine import BoundEngine
from app.text2sql.catalog import load_installation
from app.text2sql.engine import compile_engine
from app.text2sql.entity_names import Identity, named_request
from app.text2sql.list_followup import followup, remember
from app.text2sql.reader import Result
from app.text2sql.validation import Query


class UnifiedListFollowup(TestCase):
    def setUp(self):
        self.engine = object.__new__(BoundEngine)
        self.engine.installation = load_installation(
            Path(__file__).parent / "app/text2sql/installations/lunatech-review.json", environment="live")
        self.engine.labels = None
        self.engine.list_limit = 50
        self.engine.reader = Mock()
        self.engine._permit = Mock()
        self.engine._model = Mock()
        self.spec = self.engine.installation.sources["incident"]
        self.identity = Identity("customer", "account", "00000000-0000-0000-0000-000000000001", "نمونه", 1)
        self.request = named_request("تیکت‌های باز نمونه چندتاست؟")
        self.session = SimpleNamespace(previous_result=None)
        self.trace = {"request_id": "test", "session_id": "test", "sql_attempts": []}

    def test_count_followup_keeps_company_type_and_open_state_with_top(self):
        sql = ("SELECT COUNT_BIG(*) AS TotalCount FROM dbo.Incident WHERE "
               "CustomerId = @CompanyId AND CustomerIdType = @CustomerType AND StateCode = @OpenState")
        query = self.engine._bound_query(sql, {}, self.request, self.identity)
        previous = remember("incident", self.spec, query, Result(["TotalCount"], [[517]]), "count",
                            request=self.request, identity=self.identity)
        self.engine.reader.execute.return_value = Result(["TicketNumber"], [["T1"]])
        reply = self.engine._follow_previous(followup("۱۰ تاشو نشون بده"), previous, self.session, None, self.trace)
        replay = self.engine.reader.execute.call_args.args[0]
        self.assertEqual(reply["code"], "done")
        self.assertIn("TOP 10", replay.sql)
        self.assertIn("ORDER BY", replay.sql)
        self.assertEqual(replay.params, query.params)
        self.engine._model.assert_not_called()

    def test_broadened_previous_query_never_reaches_reader(self):
        query = Query("SELECT COUNT_BIG(*) AS TotalCount FROM dbo.Incident", (), ())
        previous = remember("incident", self.spec, query, Result(["TotalCount"], [[9]]), "count",
                            request=self.request, identity=self.identity)
        reply = self.engine._follow_previous(followup("لیستش"), previous, self.session, None, self.trace)
        self.assertEqual(reply["code"], "entity_filter")
        self.engine.reader.execute.assert_not_called()

    def test_first_owner_comes_from_first_row_returned_by_reader(self):
        query = compile_engine("SELECT TOP 2 OwnerIdName FROM dbo.Incident", {},
                               self.engine.installation, ("incident",), None, "query")
        previous = remember("incident", self.spec, query, Result(["OwnerIdName"], [["اول"], ["دوم"]]), "list")
        reply = self.engine._follow_previous(followup("اولیش مالکش کیه؟"), previous, self.session, None, self.trace)
        self.assertEqual(reply["answer"], "مالک مورد اول: اول")
        self.engine.reader.execute.assert_not_called()
