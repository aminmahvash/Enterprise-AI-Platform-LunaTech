from unittest import TestCase

from pydantic import ValidationError

from app.core.config import Settings
from app.text2sql.understanding import NameHint, Understanding, corrected_name, safe_text


def plan(**fields):
    return dict(kind="followup", corrected="ردیف چهارم را نشان بده", requests=[], action="record",
                ordinal=4, choice_role="unknown", keep_filters=True, answer="", **fields)


class OwnerUnderstandingTest(TestCase):
    def test_schema_rejects_unknown_fields_and_coerced_ordinal(self):
        self.assertEqual(Understanding.model_validate(plan()).ordinal, 4)
        for proposed in (plan(sql="SELECT"), {**plan(), "ordinal": "4"}):
            with self.assertRaises(ValidationError):
                Understanding.model_validate(proposed)

    def test_name_correction_requires_literal_in_user_message(self):
        hint = NameHint(literal="نیمو", corrected="نیما", role="unknown")
        self.assertEqual(corrected_name(hint, "تیکت‌های نیمو"), "نیما")
        self.assertIsNone(corrected_name(hint, "تیکت‌های باز را نشان بده"))
        distant = NameHint(literal="نیمو", corrected="حسینی", role="owner")
        self.assertIsNone(corrected_name(distant, "تیکت‌های نیمو"))

    def test_private_values_are_removed_before_transport(self):
        text = safe_text("شماره 09121234567 و password=example-password")
        self.assertNotIn("09121234567", text)
        self.assertNotIn("example-password", text)
        self.assertFalse(Settings(_env_file=None).offline_rules_enabled)
