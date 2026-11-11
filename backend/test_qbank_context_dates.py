from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
import time

from app.sql_agent.owner_followups import customer_switch_name, owner_reference, ticket_followup
from app.sql_agent.temporal_contract import question_date_bounds


class DatesAndContext(TestCase):
    def setUp(self):
        info = {"status": "observed_metadata_unambiguous", "values": [
            {"value": 0, "label": "باز"}, {"value": 1, "label": "حل شده"}]}
        self.snapshot = SimpleNamespace(catalog_version="v", semantic_version="v",
            sources={"incident": {"columns": ["StateCode"], "option_values": {"StateCode": info}}})

    def test_inclusive_jalali_range_binds_half_open_utc(self):
        text, bounds = question_date_bounds("بین ۱ مهر تا ۱۵ مهر ۱۴۰۵ چند تیکت ثبت شد؟")
        self.assertEqual(text, "چند تیکت ثبت شد؟")
        self.assertEqual([x.isoformat() for x in bounds], ["2026-09-22T20:30:00", "2026-10-07T20:30:00"])
        with self.assertRaises(ValueError):
            question_date_bounds("در ۳۱ مهر ۱۴۰۵ چند تیکت ثبت شد؟")

    def test_saturday_and_previous_solar_month(self):
        now = datetime(2026, 11, 11, 9, tzinfo=timezone.utc)
        self.assertEqual(question_date_bounds("تعداد تیکت‌های این هفته", now=now)[1][0].isoformat(), "2026-11-06T20:30:00")
        self.assertEqual(question_date_bounds("فاکتورهای ماه گذشته", now=now)[1][1].isoformat(), "2026-10-22T20:30:00")

    def test_followup_changes_customer_and_keeps_open_list(self):
        self.assertEqual(customer_switch_name("نمونه چی؟"), "نمونه")
        self.assertEqual(ticket_followup("نمونه چی؟", {}, self.snapshot), (None, ()))
        scope = dict(entity="incident", operation="list", created_at=time.time(), catalog_version="v",
                     semantic_version="v", state_codes=[0], limit=10, bound_customer={"name": "نام قبلی"})
        slots, _ = ticket_followup("نمونه چی؟", {"dialogue_v1": {"sql": scope}}, self.snapshot)
        self.assertEqual((slots["name"], slots["operation"], slots["status"]), ("نمونه", "list", "open"))
        closed, _ = ticket_followup("برگرد به تیکت‌ها؛ بسته‌ها چند تا؟", {}, self.snapshot)
        self.assertEqual((closed["operation"], closed["status"]), ("count", "StateCode:1"))

    def test_owner_requires_a_current_record_from_this_result(self):
        self.assertEqual(owner_reference("مالکش کیه؟", {}, self.snapshot), (True, None, None))
        ref = {"entity": "incident", "result_id": "x", "row_ids": ["id"]}
        ctx = {"dialogue_v1": {"row_reference": ref, "current_record": {"result_id": "x", "index": 0}}}
        self.assertEqual(owner_reference("مالکش کیه؟", ctx, self.snapshot), (True, ref, 0))
        self.assertEqual(owner_reference("مالکش کیه؟", ctx, self.snapshot, "y"), (True, None, None))
