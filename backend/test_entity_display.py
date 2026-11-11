from unittest import TestCase

from app.text2sql.entity_display import filtered_title, presentation
from app.text2sql.entity_names import Identity, NamedRequest


class EntityDisplay(TestCase):
    def test_free_sql_and_prepared_tables_remove_hidden_columns_and_deduplicate(self):
        columns = ["IncidentId", "شناسه", "OwnerIdName", "نام مالک", "CustomerIdType", "StateCode", "TicketNumber"]
        rows = [["private", "نام در دسترس نیست", "نام تأییدشده", "نام در دسترس نیست", 1, 0, "CASE-A"],
                ["private", "نام در دسترس نیست", "نام تأییدشده", "نام در دسترس نیست", 1, 1, "CASE-B"]]
        labels = {"0": "Active", "1": "Resolved"}
        result = presentation(dict(columns=columns, rows=rows), codes=labels)
        self.assertEqual(result["columns"], ["نام مالک", "وضعیت", "TicketNumber"])
        self.assertEqual(result["rows"], [["نام تأییدشده", "باز", "CASE-A"], ["نام تأییدشده", "بسته", "CASE-B"]])
        prepared = presentation(dict(columns=columns, rows=[dict(zip(columns,r)) for r in rows]), codes=labels)
        self.assertEqual(list(prepared["rows"][0].values()), result["rows"][0])

    def test_title_states_exact_scope_and_counts(self):
        identity = Identity("owner", "incident", "id", "نام کامل")
        title = filtered_title(NamedRequest("بخشی از نام", "incident", "list"), identity, 3, 7)
        self.assertEqual(title, "تیکت‌های کارشناس نام کامل (نمایش 3 از 7)")
