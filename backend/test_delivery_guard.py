from datetime import datetime, timedelta, timezone
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.sql_agent.catalog import PersonalSqlGrant
from app.sql_agent.failure_category import exception_category
from app.sql_agent.owner_diagnostics import DiagnosticBatchLimit, TraceSink
from app.sql_agent.sql_budget import BudgetCursor
from app.text2sql.catalog import Installation
from app.text2sql.live import OwnerReader
from app.text2sql.reader import ReadError
from app.text2sql.service import _approved
from app.text2sql.validation import Query


class DeliveryGuardTests(TestCase):
    def test_explicit_diagnostic_limit_still_stops_before_budget_or_sql_dispatch(self):
        sink = TraceSink.__new__(TraceSink)
        sink.lock = Lock()
        sink.sql_limit = 1
        sink.sql_reserved = 1
        connection = Mock()
        native = Mock()
        with patch("app.sql_agent.trace._owner_sink", sink), self.assertRaises(DiagnosticBatchLimit) as caught:
            BudgetCursor(connection, native).execute("SELECT 1")
        connection.budget.reserve.assert_not_called()
        native.execute.assert_not_called()
        self.assertEqual(exception_category(caught.exception, "sql"), "budget_exhausted")

    def test_reader_distinguishes_budget_from_access(self):
        client = Mock()
        for failure, expected in ((DiagnosticBatchLimit(), "budget_exhausted"), (PermissionError(), "permission")):
            client.exec_readonly.side_effect = failure
            with self.assertRaises(ReadError) as caught:
                OwnerReader(client, Mock()).execute(Query("SELECT 1", (), ()), "request")
            self.assertEqual(caught.exception.code, expected)

    def test_outside_columns_and_sources_still_fail_owner_scope(self):
        grant = PersonalSqlGrant("CRM", "review", (("dbo.Entry", ("EntryKey",)),),
                                 datetime.now(timezone.utc) + timedelta(hours=1))
        principal = SimpleNamespace(sql_grant=grant)
        spec = {"schema": "dbo", "table": "Entry", "columns": {"EntryKey": {}}}
        approved = Installation("review", "CRM", "live", {"entry": spec}, (), {})
        self.assertTrue(_approved(approved, principal, ("entry",)))
        for revised in ({**spec, "columns": {"EntryKey": {}, "Extra": {}}}, {**spec, "table": "Other"}):
            rejected = Installation("review", "CRM", "live", {"entry": revised}, (), {})
            self.assertFalse(_approved(rejected, principal, ("entry",)))
