from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.entity_scope import guarded_names
from app.text2sql.entity_names import person_name
from app.text2sql.understanding import NameHint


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
