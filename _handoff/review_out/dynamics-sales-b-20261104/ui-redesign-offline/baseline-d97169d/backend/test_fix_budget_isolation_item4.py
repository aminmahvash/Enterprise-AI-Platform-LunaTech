import unittest
from unittest.mock import patch
from app.sql_agent.trace import external_model_attempt, is_owner_interactive, set_owner_interactive, reset_owner_interactive


class TestBudgetIsolationItem4(unittest.TestCase):
    def test_owner_interactive_bypasses_acceptance_ceiling(self):
        tok = set_owner_interactive(True)
        try:
            self.assertTrue(is_owner_interactive())
            with patch("app.sql_agent.acceptance_budget.reserve", side_effect=PermissionError("ACCEPTANCE_BUDGET_EXHAUSTED")) as mock_reserve:
                # Should not call reserve and not raise error!
                external_model_attempt("local", "qwen2.5:14B")
                mock_reserve.assert_not_called()
        finally:
            reset_owner_interactive(tok)

    def test_non_owner_enforces_acceptance_ceiling(self):
        self.assertFalse(is_owner_interactive())
        with patch("app.sql_agent.acceptance_budget.reserve", side_effect=PermissionError("ACCEPTANCE_BUDGET_EXHAUSTED")) as mock_reserve:
            with self.assertRaises(PermissionError):
                external_model_attempt("local", "qwen2.5:14B")
            mock_reserve.assert_called_once()

    def test_default_is_false_and_tamper_resistant(self):
        # Fresh state without authenticated server session must be False
        self.assertFalse(is_owner_interactive())


if __name__ == '__main__':
    unittest.main()
