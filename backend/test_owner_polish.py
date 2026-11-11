from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.text2sql.display_labels import display_table
from app.text2sql.entity_scope import guarded_names
from app.text2sql.entity_names import person_name
from app.text2sql.reader import Result
from app.text2sql.understanding import NameHint
from app.text2sql.understood_engine import public_guidance, selected_fields
from app.text2sql.validation import Query


def request(**changes):
    return SimpleNamespace(**{"source": "incident", "state": "", "period": "", "names": [],
                              "entity_text": "", **changes})


class EntityScopeTest(TestCase):
    def test_omitted_entity_stays_required_for_both_count_and_list(self):
        for question in ("تیکت‌های ملک", "تعداد تیکت های ملک"):
            names = guarded_names(question, request())
            self.assertEqual([name.literal for name in names], ["ملک"])

    def test_generic_ticket_words_do_not_become_entity(self):
        for question in ("تعداد تیکت های باز چند تاست؟", "۵ مشتری برتر از نظر تیکت کدامند؟",
                         "لیست تیکت‌هایی که باز هستند را نشان بده"):
            self.assertEqual(guarded_names(question, request()), [])

    def test_titles_lookup_person_roles_and_keep_grounded_surname(self):
        for title in ("خانم", "آقای", "مهندس", "دکتر"):
            hint = NameHint(literal=f"{title} رضایی", corrected="اسم حدسی رضایی", role="unknown")
            self.assertEqual(person_name(hint, hint.literal), ("رضایی", ("incident", "contact")))
        hint = NameHint(literal="رضایی", corrected="رضایی", role="owner")
        self.assertEqual(person_name(hint, "تیکت کارشناس رضایی"), ("رضایی", ("incident",)))


class CustomerDisplayTest(TestCase):
    def test_untyped_ids_use_account_then_only_unresolved_ids_use_contact(self):
        ids = ("00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002")
        reader = Mock()
        reader.execute.side_effect = [Result([], [[ids[0], "شرکت نمونه"]]), Result([], [[ids[1], "مخاطب نمونه"]])]
        catalog = SimpleNamespace(sources={
            "account": {"schema": "dbo", "table": "Account", "key": "AccountId", "columns": {"AccountId": {}, "Name": {}}},
            "contact": {"schema": "dbo", "table": "Contact", "key": "ContactId", "columns": {"ContactId": {}, "FullName": {}}},
        })
        query = Query("SELECT CustomerId, COUNT_BIG(*) AS N FROM dbo.Incident GROUP BY CustomerId", (), ())
        trace = {"request_id": "test", "sql_attempts": []}
        with patch("app.text2sql.display_labels._approved", return_value=True), patch(
            "app.text2sql.display_labels.compile_query", side_effect=lambda sql, params, *_: Query(sql, tuple(params.values()), tuple(params))
        ):
            table = display_table(query, Result(["CustomerId", "N"], [[ids[0], 3], [ids[1], 2]]),
                                  catalog, None, reader, trace, {})
        self.assertEqual(table["rows"], [["شرکت نمونه", 3], ["مخاطب نمونه", 2]])
        self.assertEqual(reader.execute.call_args_list[0].args[0].params, ids)
        self.assertEqual(reader.execute.call_args_list[1].args[0].params, (ids[1],))


class PublicGuidanceTest(TestCase):
    def test_advice_uses_allowed_selected_fields_and_hides_record_values(self):
        prior = SimpleNamespace(request=SimpleNamespace(source="incident"), selected=0, display={
            "columns": ["شماره تیکت", "نام مالک", "Description", "Annotation", "وضعیت"],
            "rows": [["CASE-EXAMPLE", "نام نمونه", "محرمانه", "محرمانه", "باز"]],
        })
        fields = selected_fields(prior)
        self.assertEqual(set(fields), {"شماره تیکت", "نام مالک", "وضعیت"})
        guidance = public_guidance("برای CASE-EXAMPLE با نام نمونه هماهنگ کنید.", fields)
        self.assertNotIn("CASE-EXAMPLE", guidance)
        self.assertNotIn("نام نمونه", guidance)
        self.assertEqual(len(public_guidance("\n".join(["پیگیری کنید."] * 10), {}).splitlines()), 8)
