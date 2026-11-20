import unittest
from decimal import Decimal
from types import SimpleNamespace

from app.text2sql.entity_display import presentation
from app.text2sql.fluent_display import FluentAnswers, display_projection, numeric_guard, table_evidence


class DecimalDeliveryTests(unittest.TestCase):
    def setUp(self):
        spec = {"panel_columns": ("Effort",), "panel_labels": {"Effort": "مدت (دقیقه)"},
                "columns": {"Effort": {"type": "decimal"}}}
        table = presentation(
            {"columns": ["person", "figure"], "rows": [["الف", "1125.0000000000"], ["ب", Decimal("1080.126")]]},
            spec=spec, sql="SELECT person, SUM(Effort) AS figure FROM dbo.Example GROUP BY person",
        )
        self.view = display_projection({**table, "rows": [dict(zip(table["columns"], row)) for row in table["rows"]]})

    def test_equivalent_numbers_and_precision(self):
        name = self.view["minute_columns"][0]
        self.assertEqual([row[name] for row in self.view["rows"]], ["1125", "1080.13"])
        _, facts = table_evidence(self.view, "")
        for equivalent in ("1125.0000000000", "1125", "۱٬۱۲۵", "۱۱۲۵٫۰۰"):
            self.assertTrue(numeric_guard(equivalent, facts))
        for incorrect in ("۱٬۱۲۶", "1125.004", "1080.126"):
            self.assertFalse(numeric_guard(incorrect, facts))

    def test_duration_requires_an_exact_pair_and_top_row(self):
        owner = SimpleNamespace(pair_key=lambda: "owner")
        generation = iter(["۱۸ ساعت و ۴۴ دقیقه", "۱۸ ساعت و ۰٫۱۳ دقیقه", "۱۸ ساعت و ۴۵ دقیقه"])
        def generate(_profile, payload, *_args):
            durations = next(iter(payload["results"][0]["durations"].values()))
            self.assertEqual(durations, ["18 ساعت و 45 دقیقه", "18 ساعت و 0.13 دقیقه"])
            return {"answer": next(generation)}
        answers = FluentAnswers(generate, lambda _: True)
        profile = ("gemini", "test")
        view = {**self.view, "minute_aggregates": []}
        result = answers.capture(owner, "session", profile, "مدت", [], [view])
        self.assertEqual(answers.request(owner, "session", result, profile, "bad")["status"], "rejected")
        self.assertEqual(answers.request(owner, "session", result, profile, "runner-up")["status"], "rejected")
        self.assertEqual(answers.request(owner, "session", result, profile, "ok")["status"], "accepted")

    def test_duration_aggregate_has_a_guarded_rendering_without_model_arithmetic(self):
        owner = SimpleNamespace(pair_key=lambda: "owner")
        def generate(*_args):
            self.fail("Reviewed duration measures are rendered from the table")
        answers = FluentAnswers(generate, lambda _: True)
        profile = ("gemini", "test")
        result = answers.capture(owner, "session", profile, "مدت", [], [self.view])
        answer = answers.request(owner, "session", result, profile, "trace")
        self.assertEqual(answer["status"], "accepted")
        self.assertEqual(answer["answer"], "الف، 18 ساعت و 45 دقیقه\nب، 18 ساعت و 0.13 دقیقه")

    def test_alias_cannot_assign_a_duration_unit(self):
        spec = {"panel_labels": {"Value": "امتیاز"}, "columns": {"Value": {"type": "numeric"}}}
        table = presentation({"columns": ["مدت (دقیقه)"], "rows": [[200]]}, spec=spec,
                             sql="SELECT SUM(Value) AS [مدت (دقیقه)] FROM dbo.Example")
        self.assertNotIn("minute_columns", table)
