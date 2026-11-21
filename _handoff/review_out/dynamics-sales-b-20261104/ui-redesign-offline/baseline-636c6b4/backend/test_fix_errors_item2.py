import unittest
from app.providers.base import ModelServiceError
from app.services.chat_service import ChatService


class TestUnmaskedErrorsItem2(unittest.TestCase):
    def test_safe_failure_mapping_covers_all_critical_codes(self):
        codes = [
            'MODEL_TIMEOUT', 'OPENAI_TIMEOUT', 'GEMINI_TIMEOUT',
            'OPENAI_CONNECT_ERROR', 'OPENAI_NETWORK_ERROR', 'GEMINI_UNAVAILABLE',
            'MODEL_REQUEST_REJECTED', 'MODEL_JSON_INVALID', 'MODEL_OUTPUT_EMPTY',
            'MODEL_OUTPUT_INCOMPLETE', 'OPENAI_QUOTA', 'GEMINI_QUOTA',
            'BUDGET_EXHAUSTED', 'ACCEPTANCE_BUDGET_EXHAUSTED', 'PROFILE_CHANGED',
            'PROFILE_UNAVAILABLE', 'AUTH_ERROR', 'OPENAI_AUTH_FAILED',
            'INTERPRETATION_CONTRACT_INVALID', 'LOCAL_MODELS_UNAVAILABLE',
            'PROVIDER_ALL_UNAVAILABLE'
        ]
        # Inspect ChatService._personal_sql_answer implementation dictionary
        import inspect
        source = inspect.getsource(ChatService._personal_sql_answer)
        for c in codes:
            self.assertIn(f"'{c}'", source, f"Code {c} not found in ChatService error handling")

    def test_no_generic_misleading_message_in_error_handlers(self):
        import inspect
        from app.sql_agent import conversational_agent
        ca_source = inspect.getsource(conversational_agent.admit)
        self.assertNotIn('طرح مکالمه معتبر دریافت نشد', ca_source)
        cs_source = inspect.getsource(ChatService._personal_sql_answer)
        self.assertNotIn('طرح مکالمه معتبر دریافت نشد', cs_source)


if __name__ == '__main__':
    unittest.main()
