from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.bound_engine import BoundEngine
from app.text2sql.catalog import load_installation
from app.text2sql.entity_names import Identity, named_request
from app.text2sql.reader import Result


class FastEntityPath(TestCase):
    def test_open_customer_list_and_total_are_both_filtered_without_model(self):
        engine = object.__new__(BoundEngine)
        engine.installation = load_installation(Path(__file__).parent /
            "app/text2sql/installations/lunatech-review.json", environment="live")
        engine.list_limit = 50
        engine.labels = None
        engine._model = Mock()
        engine._permit = Mock()
        engine.reader = Mock()
        engine.reader.execute.side_effect = [Result(["TicketNumber"], [["T-1"]]), Result(["TotalCount"], [[1]])]
        identity = Identity("customer", "account", "00000000-0000-0000-0000-000000000001", "نام نمونه", 1)
        request = named_request("تیکت‌های باز نام نمونه")
        trace = {"session_id":"fixture", "request_id":"fixture", "sql_attempts":[]}
        response = engine._entity_query(None, None, "تیکت‌های باز نام نمونه", request, identity, trace)
        engine._model.assert_not_called()
        self.assertEqual(response["execution_path"], "prepared")
        self.assertEqual(engine.reader.execute.call_count, 2)
        for call in engine.reader.execute.call_args_list:
            query = call.args[0]
            self.assertEqual(query.params, (identity.id, identity.customer_type, 0))
            self.assertIn("[StateCode] = ?", query.sql)
        self.assertIsNone(engine._fast_query(replace(request, simple=False), identity, trace))
