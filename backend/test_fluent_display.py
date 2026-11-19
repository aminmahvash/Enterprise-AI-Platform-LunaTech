import json
import unittest
from decimal import Decimal
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.providers.base import ModelResponse, ModelServiceError
from app.sql_agent.owner_diagnostics import TraceSink
from app.text2sql.fluent_display import FluentAnswers, display_projection, numeric_guard, table_evidence
from app.text2sql.live import OwnerModel


class DisplayEvidenceTests(unittest.TestCase):
    def test_visible_values_only(self):
        table = {"columns": ["Id", "نام مشتری", "تعداد تیکت", "وضعیت"], "rows": [
            {"Id": "01234567-8912-abcd-ef12-012345678901", "نام مشتری": "الف", "تعداد تیکت": 50, "وضعیت": "باز (کد 91)"},
            {"Id": "12345678-8912-abcd-ef12-012345678901", "نام مشتری": "ب", "تعداد تیکت": 30, "وضعیت": "بسته (کد 92)"},
        ]}
        view = display_projection(table)
        stats, numbers = table_evidence(view, "۲ مشتری")
        self.assertEqual(view["columns"], ["نام مشتری", "تعداد تیکت", "وضعیت"])
        self.assertEqual(view["rows"][0]["وضعیت"], "باز")
        self.assertEqual(stats["columns"]["تعداد تیکت"]["row_share_percent"], ["62.5", "37.5"])
        self.assertEqual(stats["columns"]["تعداد تیکت"]["first_minus_second"], "20.0")
        for answer, accepted in [
            ("الف ۵۰ تیکت دارد.", True), ("تفاضل ٢٠٫٠ است", True), ("سهم ۶۲٫۵٪ است", True),
            ("سهم ۵۰٪ است", False), ("کد ۹۱", False), ("مقدار ۸۱", False),
            ("شناسه 01234567-8912-abcd-ef12-012345678901", False),
        ]:
            with self.subTest(answer=answer):
                self.assertEqual(numeric_guard(answer, numbers), accepted)

    def test_rejected_explanation_can_be_retried_in_same_session(self):
        owner = SimpleNamespace(pair_key=lambda: "owner")
        generation = iter([{"answer": "عدد ۹۹"}, {"answer": "عدد ۱۲"}])
        answers = FluentAnswers(lambda *_: next(generation), lambda _: True)
        result = answers.capture(owner, "session", ("gemini", "chosen"), "چند مورد؟", ["SELECT 1"],
                                 [{"columns": ["تعداد"], "rows": [{"تعداد": Decimal(12)}]}])
        self.assertIsNone(answers.request(owner, "other", result, ("gemini", "chosen"), "wrong"))
        first = answers.request(owner, "session", result, ("gemini", "chosen"), "first")
        self.assertEqual(first["status"], "rejected")
        self.assertNotIn("answer", first)
        self.assertEqual(answers.request(owner, "session", result, ("gemini", "chosen"), "retry")["status"], "accepted")

    def test_provider_error_traces_shape_and_exception_without_values(self):
        owner = SimpleNamespace(pair_key=lambda: "owner")
        profile = ("gemini", "chosen")

        def fail(*_):
            raise ValueError("sensitive exception text")

        for generator, details in (
                (lambda *_: {"answer": ["sensitive value"], "sensitive key": 10},
                 {"failure_origin": "answer_contract", "response_kind": "dict", "field_count": 2,
                  "answer_present": True, "answer_kind": "list"}),
                (fail, {"failure_origin": "exception", "exception_type": "ValueError", "response_kind": "unavailable"})):
            answers = FluentAnswers(generator, lambda _: True)
            result = answers.capture(owner, "session", profile, "چند مورد؟", [],
                                     [{"columns": ["تعداد"], "rows": [{"تعداد": 12}]}])
            with patch("app.text2sql.fluent_display.event") as event:
                response = answers.request(owner, "session", result, profile, "trace-id")
            self.assertEqual(response["status"], "provider_error")
            event.assert_called_once_with("trace-id", "fluent_answer_guard", status="provider_error", **details)
            with TemporaryDirectory() as folder:
                sink = TraceSink(folder, "fixture", None, "build")
                sink.emit("trace-id", "fluent_answer_guard",
                          {"status": "provider_error", **details, "raw_value": "sensitive value"})
                diagnostic = json.loads(sink.path.read_text(encoding="utf-8"))
            self.assertTrue(all(diagnostic[key] == value for key, value in details.items()))
            self.assertNotIn("raw_value", diagnostic)


    def test_invalid_provider_json_reports_parser_type_and_shape(self):
        model = OwnerModel(None, Mock())
        for output, response_kind, parser_type in (
                ("unparseable", "str", "JSONDecodeError"),
                ('["private cell"]', "list", "ValueError")):
            with self.subTest(response_kind=response_kind), self.assertRaises(ModelServiceError) as caught:
                delegate = Mock()
                delegate.generate.return_value = ModelResponse(output)
                model._generate(delegate, {"provider": "local"}, {}, "fluent_display", "trace", "")
            failure = caught.exception
            self.assertEqual(failure.code, "MODEL_JSON_INVALID")
            self.assertEqual(failure.fluent_response_shape, {
                "failure_origin": "provider_json", "parser_exception_type": parser_type,
                "response_kind": response_kind, "output_chars": len(output),
            })
