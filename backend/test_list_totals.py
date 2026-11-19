from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.reader import Result
from app.text2sql.understood_sql import CREATED_FIELD, Filter, record_query, RecordScope
from test_owner_dashboard import install


class ListTotalsTests(TestCase):
    def test_capped_reader_list_recounts_under_the_same_filter_and_keeps_full_total(self):
        installation = install("Records")
        spec = installation.sources["records"]
        spec["panel_columns"] = ("Kind", CREATED_FIELD)
        filters = (Filter("Kind", "population", "=", 1, "گروه"),)
        scope = RecordScope("records", (), ()).with_filters(filters)
        page = record_query(scope, installation, "list", filters, 25)
        items = Result(["Kind"], [[1]] * 25, True)
        engine = SimpleNamespace(installation=installation,
                                 _read=Mock(return_value=Result(["TotalCount"], [[35]])),
                                 _scalar=UnderstoodEngine._scalar,
                                 _present_result=lambda *a, **k: {"rows": [], "columns": []},
                                 _single_company=lambda *_: None, _scope_label=lambda *a, **k: "منبع",
                                 _reply=lambda *a, **k: k)
        request = SimpleNamespace(operation="list", source="records")
        session = SimpleNamespace()
        reply = UnderstoodEngine._finish(engine, request, page, items, filters, (), 50, None, session,
                                         {"session_id": "fixture"}, None, scope=scope)
        self.assertEqual(reply["answer"], "نمایش 25 مورد از 35")
        self.assertEqual(reply["page_summary"], reply["table"]["title"])
        self.assertEqual(session.understood_list.total, 35)
        query = engine._read.call_args.args[0]
        self.assertIn("COUNT_BIG([EntryKey])", query.sql)
        self.assertIn("[Kind] = ?", query.sql)
        self.assertEqual(query.params, (1,))
