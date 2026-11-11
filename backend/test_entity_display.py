from unittest import TestCase

from app.text2sql.entity_display import detail_projection, filtered_title, presentation
from app.text2sql.entity_names import Identity, NamedRequest


class EntityDisplay(TestCase):
    def test_free_sql_and_prepared_tables_remove_hidden_columns_and_deduplicate(self):
        columns = ["IncidentId", "شناسه", "OwnerIdName", "نام مالک", "CustomerIdType", "StateCode", "TicketNumber"]
        rows = [["private", "نام در دسترس نیست", "نام تأییدشده", "نام در دسترس نیست", 1, 0, "CASE-A"],
                ["private", "نام در دسترس نیست", "نام تأییدشده", "نام در دسترس نیست", 1, 1, "CASE-B"]]
        labels = {"0": "Active", "1": "Resolved"}
        result = presentation(dict(columns=columns, rows=rows), codes=labels)
        self.assertEqual(result["columns"], ["نام مالک", "وضعیت", "شماره تیکت"])
        self.assertEqual(result["rows"], [["نام تأییدشده", "باز (کد 0)", "CASE-A"],
                                          ["نام تأییدشده", "بسته (کد 1)", "CASE-B"]])
        prepared = presentation(dict(columns=columns, rows=[dict(zip(columns,r)) for r in rows]), codes=labels)
        self.assertEqual(list(prepared["rows"][0].values()), result["rows"][0])

    def test_verified_status_labels_and_utc_date_use_physical_columns(self):
        result = presentation({"columns": ["s", "r", "when"], "rows": [[0, 7, "2026-10-22T20:30:00"]]},
            source="incident", spec={"columns": {"CreatedOn": {"timezone": "UTC"}},
                                    "codes": {"StateCode": {"0": "باز"}, "StatusCode": {"7": "ارجاع"}}},
            sql="SELECT StateCode AS s, StatusCode AS r, CreatedOn AS [when] FROM dbo.Incident")
        self.assertEqual(result["rows"], [["باز (کد 0)", "ارجاع (کد 7)", "1405/08/01 00:00"]])
        unknown = presentation({"columns": ["StatusCode"], "rows": [[7]]}, source="invoice")
        self.assertEqual(unknown["rows"], [["کد 7 (معادل تأیید نشده)"]])

    def test_record_projection_stays_within_whitelist(self):
        spec = dict(schema="dbo", table="Incident", columns={"TicketNumber": {}, "StateCode": {}})
        sql = "SELECT TOP (10) TicketNumber FROM dbo.Incident WHERE StateCode = @state"
        result = detail_projection(sql, "incident", spec)
        self.assertIn("[Incident].[StateCode]", result)
        self.assertNotIn("Title", result)
        self.assertIn("= @state", result)

    def test_driver_decimal_strings_display_with_separators_without_rounding(self):
        result = presentation({"columns": ["TotalAmount", "AverageAmount"], "rows": [["1234567.0000", "987654.123450"]]})
        self.assertEqual(result["rows"], [["1,234,567", "987,654.12345"]])

    def test_title_states_exact_scope_and_counts(self):
        identity = Identity("owner", "incident", "id", "نام کامل")
        title = filtered_title(NamedRequest("بخشی از نام", "incident", "list"), identity, 3, 7)
        self.assertEqual(title, "تیکت‌های کارشناس نام کامل (نمایش 3 از 7)")
