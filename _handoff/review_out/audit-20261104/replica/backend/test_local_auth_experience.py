"""Automated verification test for Local Auth / Launcher experience.

Tests:
1. One-time bootstrap token exchange sets session cookie.
2. Token is atomic and cannot be reused.
3. Refresh: status check with cookie succeeds without token.
4. Token expiration: expired bootstrap or session rejected.
5. Logout: session revoked on server and cookie deleted.
6. Host/Origin flexibility: both 127.0.0.1 and localhost supported.
"""
import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from app.core.auth import Principal
from app.sql_agent.owner_session import OwnerSessions, create_session_app, COOKIE
from fastapi.testclient import TestClient


class TestLocalAuthExperience(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 31, 12, 0, 0, tzinfo=timezone.utc)
        self.clock = lambda: self.now
        self.principal = Principal("test_owner", "LunaGroup_MSCRM", "local_owner_session")
        self.container = SimpleNamespace(
            chat_service=Mock(),
            model_registry=SimpleNamespace(list=lambda: [])
        )
        self.profile = {"id": "test-prof", "provider": "local", "model": "qwen2.5vl:7b"}
        self.expires_at = self.now + timedelta(hours=4)
        
        from app.core.config import Settings
        self.settings = Settings(_env_file=None, sql_driver="synthetic")
        
        self.app = create_session_app(
            self.settings, self.principal, self.container, self.profile,
            expires_at=self.expires_at, clock=self.clock
        )
        
        # TestClient with 127.0.0.1
        async def loopback_127(scope, receive, send):
            await self.app({**scope, "client": ("127.0.0.1", 52000)}, receive, send)
            
        self.client_127 = TestClient(
            loopback_127,
            base_url="http://127.0.0.1:18001",
            headers={"Origin": "http://127.0.0.1:18001"},
            raise_server_exceptions=False
        )

        # TestClient with localhost
        async def loopback_local(scope, receive, send):
            await self.app({**scope, "client": ("127.0.0.1", 52001)}, receive, send)
            
        self.client_local = TestClient(
            loopback_local,
            base_url="http://localhost:18001",
            headers={"Origin": "http://localhost:18001"},
            raise_server_exceptions=False
        )

    def test_one_time_token_and_cookie_session_lifecycle(self):
        # 1. Bootstrap token issuance
        token = self.app.state.owner_sessions.issue_bootstrap()
        self.assertTrue(len(token) >= 32)
        
        # 2. Exchange bootstrap token
        resp = self.client_127.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json().get("authenticated"))
        self.assertIn(COOKIE, resp.cookies)
        
        # 3. Token cannot be reused (one-time)
        reuse_resp = self.client_127.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(reuse_resp.status_code, 401)
        
        # 4. Refresh simulation: call /api/local-owner/status using cookie
        status_resp = self.client_127.get("/api/local-owner/status")
        self.assertEqual(status_resp.status_code, 200)
        self.assertTrue(status_resp.json().get("authenticated"))
        self.assertTrue(status_resp.json().get("owner_session"))
        
        # 5. Logout simulation
        logout_resp = self.client_127.post("/api/local-owner/logout")
        self.assertEqual(logout_resp.status_code, 200)
        self.assertTrue(logout_resp.json().get("logged_out"))
        
        # 6. Post-logout status is unauthenticated
        status_after_logout = self.client_127.get("/api/local-owner/status")
        self.assertEqual(status_after_logout.status_code, 200)
        self.assertFalse(status_after_logout.json().get("authenticated"))

    def test_expired_token_and_expired_session(self):
        # 1. Bootstrap expires after 90 seconds
        token = self.app.state.owner_sessions.issue_bootstrap()
        self.now += timedelta(seconds=95)
        resp = self.client_127.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(resp.status_code, 401)
        
        # 2. Session created before expiration expires when time passes expires_at
        now2 = datetime(2026, 10, 31, 14, 0, 0, tzinfo=timezone.utc)
        clock2 = lambda: now2
        app2 = create_session_app(
            self.settings, self.principal, self.container, self.profile,
            expires_at=now2 + timedelta(hours=2), clock=clock2
        )
        async def loopback2(scope, receive, send):
            await app2({**scope, "client": ("127.0.0.1", 52002)}, receive, send)
            
        client2 = TestClient(
            loopback2,
            base_url="http://127.0.0.1:18001",
            headers={"Origin": "http://127.0.0.1:18001"},
            raise_server_exceptions=False
        )
        t2 = app2.state.owner_sessions.issue_bootstrap()
        resp2 = client2.post("/api/local-owner/bootstrap", json={"bootstrap": t2})
        self.assertEqual(resp2.status_code, 200)
        
        # Status is valid right now
        status_now = client2.get("/api/local-owner/status")
        self.assertTrue(status_now.json().get("authenticated"))
        
        # Fast forward past session expiry
        now2 += timedelta(hours=2, seconds=1)
        status_expired = client2.get("/api/local-owner/status")
        self.assertEqual(status_expired.status_code, 200)
        self.assertFalse(status_expired.json().get("authenticated"))

    def test_localhost_support(self):
        # Verify that accessing via http://localhost:18001 works seamlessly
        ready_resp = self.client_local.get("/api/local-owner/ready")
        self.assertEqual(ready_resp.status_code, 200)
        self.assertTrue(ready_resp.json().get("ready"))
        
        token = self.app.state.owner_sessions.issue_bootstrap()
        resp = self.client_local.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json().get("authenticated"))


if __name__ == "__main__":
    unittest.main()
