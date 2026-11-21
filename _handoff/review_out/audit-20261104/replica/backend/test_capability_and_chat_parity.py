"""Offline Acceptance Tests for Chat Capability & Stream Parity Fix.

Verifies:
1. Fix for Request ID: 1571b4d8-3cf2-4fc4-aa16-61444232c254:
   - "چه کارهایی میتونی بکنی؟" routes to capability intro deterministically.
   - stream_ask() yields valid dict events, 0 AttributeError, 0 502 errors.
   - Zero LLM and zero SQL database calls required.
2. Semantic parity between ask() and stream_ask():
   - Exactly identical answer text, kind, provider ("system"), and model ("catalog").
3. Polite handling for out-of-scope general questions:
   - Both ask() and stream_ask() respond gracefully without crashing.
4. Offline guard enforcement:
   - 0 forbidden network, 0 external sockets.
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath("backend"))

from test_offline_guard import (
    install_early_offline_guards,
    assert_harness_clean,
    reset_harness_loggers,
)
install_early_offline_guards()

from app.core.auth import Principal
from test_golden import build_chat_service

TEST_PRINCIPAL = Principal(user_id="user-qa-001", organization_id="ORG-LUNATECH-A", auth_source="test_cert")


class TestCapabilityAndChatParity(unittest.TestCase):
    def setUp(self):
        reset_harness_loggers()
        self.service = build_chat_service()

    def tearDown(self):
        assert_harness_clean()

    def test_01_capability_intro_ask_deterministic_no_llm_no_sql(self):
        """Ask 'چه کارهایی میتونی بکنی؟' returns full capability catalog with 0 LLM/SQL calls."""
        sid = "test-session-cap-ask-001"
        self.service.session_store.bind_session(sid, TEST_PRINCIPAL.organization_id, TEST_PRINCIPAL.user_id)

        res = self.service.ask("چه کارهایی میتونی بکنی؟", session_id=sid, principal=TEST_PRINCIPAL)

        self.assertEqual(res.kind, "general")
        self.assertEqual(res.provider, "system")
        self.assertEqual(res.model, "catalog")
        self.assertIn("تیکت‌ها", res.answer)
        self.assertIn("مشتریان", res.answer)
        self.assertIn("وظایف (Tasks)", res.answer)
        self.assertIn("فرصت‌های فروش", res.answer)
        self.assertIn("تحلیل‌های آماری", res.answer)
        self.assertIn("پایگاه دانش", res.answer)
        self.assertFalse(res.meta.get("query_executed"))
        self.assertEqual(res.meta.get("category"), "capabilities")

    def test_02_capability_intro_stream_ask_parity_no_crash(self):
        """stream_ask('چه کارهایی میتونی بکنی؟') yields valid events with zero AttributeError or 502."""
        sid_ask = "test-session-cap-ask-002"
        sid_stream = "test-session-cap-stream-002"
        self.service.session_store.bind_session(sid_ask, TEST_PRINCIPAL.organization_id, TEST_PRINCIPAL.user_id)
        self.service.session_store.bind_session(sid_stream, TEST_PRINCIPAL.organization_id, TEST_PRINCIPAL.user_id)

        q = "چه کارهایی میتونی بکنی؟"

        # Ask result
        res_ask = self.service.ask(q, session_id=sid_ask, principal=TEST_PRINCIPAL)

        # Stream result
        events = list(self.service.stream_ask(q, session_id=sid_stream, principal=TEST_PRINCIPAL))

        self.assertGreaterEqual(len(events), 3)
        meta_ev = next(e for e in events if e.get("type") == "meta")
        chunk_evs = [e.get("content", "") for e in events if e.get("type") == "chunk"]
        done_ev = next(e for e in events if e.get("type") == "done")

        stream_answer = "".join(chunk_evs)

        # Strict parity check
        self.assertEqual(stream_answer, res_ask.answer)
        self.assertEqual(meta_ev.get("provider"), "system")
        self.assertEqual(meta_ev.get("model"), "catalog")
        self.assertEqual(meta_ev.get("kind"), "general")
        self.assertFalse(done_ev.get("cancelled"))

    def test_03_out_of_scope_general_chat_no_crash(self):
        """Out of scope chat ('یک جوک بگو') answers politely without AttributeError in stream."""
        sid = "test-session-oos-003"
        self.service.session_store.bind_session(sid, TEST_PRINCIPAL.organization_id, TEST_PRINCIPAL.user_id)

        # Ask
        res = self.service.ask("یک جوک بگو", session_id=sid, principal=TEST_PRINCIPAL)
        self.assertEqual(res.kind, "general")
        self.assertIn("دامنه اطلاعات من قرار ندارد", res.answer)

        # Stream
        events = list(self.service.stream_ask("یک جوک بگو", session_id=sid, principal=TEST_PRINCIPAL))
        chunk_evs = [e.get("content", "") for e in events if e.get("type") == "chunk"]
        stream_ans = "".join(chunk_evs)
        self.assertEqual(stream_ans, res.answer)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(TestCapabilityAndChatParity)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
