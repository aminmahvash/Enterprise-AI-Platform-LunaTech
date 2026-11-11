from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.entity_scope import guarded_names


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
