"""The transient policy retries the current stage and keeps terminal attempts bounded."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.providers.base import ModelServiceError
from app.text2sql.fluent_display import FluentAnswers
from app.text2sql.model_retry import BUSY_MESSAGE, retry_progress, run_model_stage


def busy(status=503):
    return ModelServiceError("service_busy", "upstream unavailable", status)


class ProviderRetryTest(TestCase):
    @patch("app.text2sql.model_retry.uniform", return_value=0)
    @patch("app.text2sql.model_retry.sleep")
    def test_two_transient_failures_only_repeat_the_failed_stage(self, wait, _):
        sql = Mock(return_value=[[18]])
        rows = sql()
        send = Mock(side_effect=[busy(), busy(), {"answer": "۱۸"}])
        progress = Mock()
        with retry_progress(progress):
            result = run_model_stage(send, stage="fluent_display", request_id="synthetic", cloud=True)
        self.assertEqual(result["answer"].translate(str.maketrans("۱۸", "18")), str(rows[0][0]))
        sql.assert_called_once()
        self.assertEqual([call.args[0] for call in wait.call_args_list], [1, 3])
        self.assertEqual([call.args[0] for call in progress.call_args_list], [2, 3])

    @patch("app.core.request_lifetime.Lifetime.wait")
    def test_terminal_busy_keeps_the_original_fluent_result_available(self, _):
        provider = Mock(side_effect=busy())

        def generate(profile, payload, request_id, system):
            return run_model_stage(provider, stage="fluent_display", request_id=request_id, cloud=True)

        fluent = FluentAnswers(generate, lambda _: True)
        principal = SimpleNamespace(pair_key=lambda: "owner")
        model = ("gemini", "synthetic")
        result = fluent.capture(principal, "chat", model, "تعداد", [], [{"columns": ["تعداد"], "rows": [{"تعداد": 18}]}])
        outcome = fluent.request(principal, "chat", result, model, "attempts")
        self.assertEqual(outcome["message"], BUSY_MESSAGE)
        self.assertEqual(outcome["status"], "provider_temporary")
        self.assertEqual(provider.call_count, 3)
        provider.side_effect = None
        provider.return_value = {"answer": "۱۸"}
        self.assertEqual(fluent.request(principal, "chat", result, model, "retry")["status"], "accepted")

    @patch("app.text2sql.model_retry.uniform", return_value=0)
    @patch("app.text2sql.model_retry.sleep")
    def test_retry_after_is_respected_without_crossing_the_wait_budget(self, wait, _):
        allowed = busy(429)
        allowed.retry_after_seconds = 12
        denied = busy(429)
        denied.retry_after_seconds = 10
        send = Mock(side_effect=[allowed, denied])
        with self.assertRaises(ModelServiceError):
            run_model_stage(send, stage="understand", request_id="synthetic", cloud=True)
        wait.assert_called_once_with(12)
        self.assertEqual(send.call_count, 2)

    @patch("app.text2sql.model_retry.sleep")
    def test_json_repair_adds_only_one_format_reminder(self, _):
        malformed = ModelServiceError("MODEL_JSON_INVALID", "format", 502)
        send = Mock(side_effect=malformed)
        with self.assertRaises(ModelServiceError):
            run_model_stage(send, stage="understand", request_id="synthetic", cloud=True)
        self.assertEqual([call.args[0] for call in send.call_args_list], [False, True])
