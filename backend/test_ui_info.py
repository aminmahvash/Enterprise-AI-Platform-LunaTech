"""Owner UI metadata must stay behind the owner boundary and off the SQL path."""
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.core.auth import Principal
from app.core.config import Settings
from app.sql_agent.catalog import ActiveSourcesSnapshot, PersonalSqlGrant
from app.sql_agent.owner_session import create_session_app


class UiInfoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name)
        self.trace_path = folder / "owner-trace.jsonl"
        self.metrics_path = folder / "metrics.jsonl"
        self.now = datetime.now(timezone.utc)
        expires = self.now + timedelta(hours=1)
        source = {"schema": "dbo", "physical_name": "Incident", "columns": ["IncidentId"],
                  "metadata_status": "verified_visible_metadata", "semantic": {"label_fa": "تیکت"}}
        self.snapshot = ActiveSourcesSnapshot({"incident": source}, (), "test")
        grant = PersonalSqlGrant("LunaGroup_MSCRM", "test", (("dbo.Incident", ("IncidentId",)),), expires)
        principal = OwnerPrincipal("owner", "organization", "local_owner_session", grant)
        self.service = Mock()
        self.app = create_session_app(Settings(_env_file=None, sql_agent_log_path=str(self.metrics_path)),
            principal, SimpleNamespace(chat_service=self.service),
            {"id": "fixture", "model": "fixture", "provider": "local"},
            expires_at=expires, port=18005)
        self.app.state.owner_trace = SimpleNamespace(
            snapshot=self.snapshot, path=self.trace_path, folder=folder, backups=1, pseudo=lambda _: "trace")
        self.origin = "http://127.0.0.1:18005"
        async def loopback(scope, receive, send):
            await self.app({**scope, "client": ("127.0.0.1", 52000)}, receive, send)
        self.client = TestClient(loopback, base_url=self.origin, headers={"Origin": self.origin})
        self.addCleanup(self.client.close)

    def login(self):
        token = self.app.state.owner_sessions.issue_bootstrap()
        response = self.client.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(response.status_code, 200)

    def test_requires_authenticated_owner(self):
        self.assertEqual(self.client.get("/api/ui_info").status_code, 401)

    def test_get_reads_only_metadata_and_aggregated_usage(self):
        self.login()
        # Pick a fixed point within the same Tehran day as the endpoint's clock.
        from app.api.ui_info import TEHRAN
        base = self.now.astimezone(TEHRAN).replace(hour=12, minute=0, second=0, microsecond=0)
        common = {"trace_id": "trace", "secret": "fixture-private"}
        trace_rows = [
            dict(common, event="request_received", utc=base.isoformat()),
            dict(common, event="external_model_attempt", utc=base.isoformat(), provider="local", model="fixture"),
            dict(common, event="request_completed", utc=(base + timedelta(seconds=2)).isoformat()),
            dict(trace_id="yesterday", event="external_model_attempt",
                 utc=(base - timedelta(days=1)).isoformat(), provider="local", model="old-model"),
        ]
        self.trace_path.write_text("".join(json.dumps(row) + "\n" for row in trace_rows), encoding="utf-8")
        self.metrics_path.write_text(json.dumps({"request_id": "id",
            "tokens": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "question": "fixture-private"}), encoding="utf-8")
        before = (self.trace_path.read_bytes(), self.metrics_path.read_bytes())
        with patch("pyodbc.connect", side_effect=AssertionError("SQL forbidden")) as connect:
            response = self.client.get("/api/ui_info")
            self.assertEqual(response.status_code, 200, response.text)
            connect.assert_not_called()
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["tables"], [{"name": "Incident", "label": "تیکت"}])
        self.assertEqual(response.json()["today"], [{"provider": "local", "model": "fixture", "requests": 1,
            "timings": 1, "elapsed_ms": 2000, "input_tokens": 10, "output_tokens": 5,
            "total_tokens": 15, "usage_samples": 1}])
        self.assertNotIn("fixture-private", response.text)
        self.assertEqual(before, (self.trace_path.read_bytes(), self.metrics_path.read_bytes()))
        self.assertEqual(self.service.mock_calls, [])

    def test_write_methods_rejected(self):
        self.login()
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                self.assertEqual(self.client.request(method, "/api/ui_info").status_code, 403)
        self.assertFalse(self.trace_path.exists())
        self.assertFalse(self.metrics_path.exists())


@dataclass(frozen=True)
class OwnerPrincipal(Principal):
    sql_grant: object = None


if __name__ == "__main__":
    unittest.main()
