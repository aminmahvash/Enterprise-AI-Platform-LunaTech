from decimal import Decimal

import unittest

from app.text2sql.fluent_answer import facts, numeric_guard, result_evidence


def evidence():
    result, allowed = result_evidence(["amount", "label", "date"], [
        ["1000.50", "الف", "2026-11-15"], ["2000.50", "ب", None],
    ], ["amount"])
    return result, allowed | set(facts("۵ مشتری"))


class FluentAnswerTest(unittest.TestCase):
    def test_numeric_guard(self):
        for answer, valid in [
            ("جمع 3001 است.", True),
            ("جمع 3100 است.", False),
            ("۵ مشتری و مقدار ١٠٠٠٫٥٠", True),
            ("۳٬۰۰۱ و 2,000.50", True),
            ("میانگین ۱۵۰۰٫۵", True),
            ("سهم ۳۳٫۳۴ درصد است.", True),
            ("سهم ۵ درصد است.", False),
            ("سهم ۱۰۰۰٫۵۰٪ است.", False),
            ("تاریخ ۱۴۰۵/۸/۲۴", True),
            ("تاریخ ۱۴۰۵/۸/۲۵", False),
        ]:
            with self.subTest(answer=answer):
                self.assertIs(numeric_guard(answer, evidence()[1]), valid)

    def test_statistics_include_all_returned_rows(self):
        rows = [[Decimal(5)] for _ in range(21)]
        result, allowed = result_evidence(["amount"], rows, total=200)
        assert len(result["rows"]) == 20
        assert result["statistics"] == {
            "total_count": 200, "returned_count": 21,
            "numeric_columns": {"amount": {"sum": "105", "mean": "5", "min": "5", "max": "5",
                                            "row_share_percent": ["4.76"] * 21}},
        }
        assert numeric_guard("۲۰۰ مورد و ۴٫۷۶٪", allowed)
