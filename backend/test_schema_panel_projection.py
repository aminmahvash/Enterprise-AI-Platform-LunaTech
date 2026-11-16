"""Keep the protected baseline and require the declared, approved join."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.catalog import load_installation
from app.text2sql.schema_metadata import qualified
from app.text2sql.schema_projection import compile_installation
from app.text2sql.understood_sql import Filter, compile_scope
from app.text2sql.validation import InvalidQuery


class SchemaPanelProjectionTest(TestCase):
    def test_overlay_adds_owner_join_without_replacing_base(self):
        base = load_installation(Path(__file__).parent / "app/text2sql/installations/lunatech-review.json",
                                 environment="live")
        physical = qualified("dbo", "SystemUser")
        cols = {"SystemUserId": {"type": "uniqueidentifier"}, "IsDisabled": {"type": "bit"},
                "InternalEMailAddress": {"type": "nvarchar"}}
        snapshot = SimpleNamespace(sources={"systemuser": {"schema": "dbo", "physical_name": "SystemUser",
                                                              "id_column": "SystemUserId", "columns": list(cols)}})
        overlay = {physical: {"structure": {"schema": "dbo", "table": "SystemUser", "columns": cols},
                              "proposal": {"table_title": "کاربران", "columns": {}}}}
        selected = compile_installation(base, snapshot, overlay)
        self.assertEqual(selected.sources["incident"], base.sources["incident"])
        self.assertEqual(selected.sources["systemuser"]["codes"]["IsDisabled"]["0"], "فعال")
        sql = ("SELECT TOP (1) u.InternalEMailAddress, COUNT_BIG(i.IncidentId) AS TotalCount "
               "FROM dbo.Incident AS i JOIN dbo.SystemUser AS u ON i.OwnerId = u.SystemUserId "
               "WHERE i.StateCode = @state GROUP BY u.SystemUserId, u.InternalEMailAddress")
        filters = (Filter("StateCode", "state", "=", 0, "باز"),)
        compiled = compile_scope(sql, {"state": 0}, selected, "incident", "aggregate", filters, 1, "desc",
                                 related=("systemuser",))
        self.assertEqual(compiled.params, (0,))
        for wrong in (sql.replace("i.OwnerId =", "i.CustomerId ="), sql.replace("i.StateCode", "StateCode")):
            with self.assertRaises(InvalidQuery):
                compile_scope(wrong, {"state": 0}, selected, "incident", "aggregate", filters, 1, "desc",
                              related=("systemuser",))
