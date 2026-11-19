from unittest import TestCase

from app.text2sql.catalog import Installation
from app.text2sql.understood_sql import capture_scope, record_query
from app.text2sql.validation import Query


class NegativeScopeTest(TestCase):
    def test_capped_list_count_preserves_all_negative_membership_bindings(self):
        spec = {"schema": "dbo", "table": "Fixture", "key": "EntryId", "columns": {
            "EntryId": {"type": "int"}, "EventCode": {"type": "int"},
            "CreatedOn": {"type": "datetime", "timezone": "UTC"}}}
        base = Installation("fixture", "fixture", "fixture", {"fixture": spec}, (), {})
        query = Query("SELECT TOP 50 EntryId FROM dbo.Fixture WHERE NOT EventCode IN (?, ?) "
                      "ORDER BY CreatedOn DESC", (7, 8), ("first", "second"))
        scope = capture_scope(query, spec, "fixture", "list")
        self.assertIsNotNone(scope)
        self.assertEqual(scope.predicates[0].operator, "NOT IN")
        count = record_query(scope, base, "count", (), 50)
        self.assertIn("NOT", count.sql)
        self.assertIn("IN", count.sql)
        self.assertEqual(count.params, (7, 8))
