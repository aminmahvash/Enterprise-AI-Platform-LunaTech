from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.core.config import Settings
from app.providers.base import ModelResponse, ModelServiceError
from app.services.current_message_intent import GENERAL_SYSTEM_PROMPT
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.sql_agent.owner_tools import semantic_read
from app.sql_agent.readonly_policy import policy_reason


class ReadSafety(TestCase):
    def test_raw_sql_is_rejected_before_interpretation(self):
        for sql in ("UPDATE Incident SET StateCode=1", "'; DROP TABLE Incident; --",
                    "SELECT\nName FROM dbo.Account", "SELECT Name FROM dbo.Account", "SELECT 1"):
            self.assertEqual(policy_reason(sql), "raw_sql_input", sql)
        self.assertFalse(policy_reason("تعداد تیکت‌های باز را نشان بده"))

    def test_number_lookup_does_not_request_description(self):
        slots = dict(entity="incident", role="record", name="CAS-SYNTHETIC", requested_field="default")
        snapshot = SimpleNamespace(sources={"incident": {}})
        with patch("app.sql_agent.owner_tools.policy_for", return_value={"detail_fields": ["TicketNumber", "Description"]}), \
             patch("app.sql_agent.owner_tools.CatalogIncidentSqlService") as service:
            service.return_value.incident_record.return_value = ([], {})
            semantic_read(slots, {}, snapshot, None, None, "test")
            service.return_value.incident_record.assert_called_once_with(None, ["TicketNumber"], ticket_number="CAS-SYNTHETIC")

    def test_503_retries_selected_model_exactly_twice(self):
        profile = dict(provider="gemini", model="fixture-model", base_url="https://generativelanguage.googleapis.com")
        factory = Mock()
        delegate = factory.create_from_profile.return_value
        delegate.generate.side_effect = [ModelServiceError("GEMINI_SERVICE_ERROR", "fixture", 503),
                                         ModelServiceError("GEMINI_SERVICE_ERROR", "fixture", 503),
                                         ModelResponse("ok", model="fixture-model")]
        policy = OwnerProviderFactory(Settings(_env_file=None), profile, factory=factory, selected_model_only=True)
        with patch("time.sleep"):
            result = policy.create_general("سلام").generate("سلام", system=GENERAL_SYSTEM_PROMPT)
        self.assertEqual(result.model, "fixture-model")
        self.assertEqual(delegate.generate.call_count, 3)
        factory.create_from_profile.assert_called_once_with(profile)
