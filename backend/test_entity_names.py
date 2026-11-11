from types import SimpleNamespace
from unittest import TestCase

from app.text2sql.entity_names import candidates, named_request, normalize_name
from app.text2sql.reader import Result


class EntityNames(TestCase):
    def test_plural_spelling_and_followup_keep_the_original_operation(self):
        first = named_request("تیکت های باز نمونه رو نشون بده")
        self.assertEqual((first.name, first.source, first.operation, first.opened),
                         ("نمونه", "incident", "list", True))
        follow = named_request("نام دیگر چطور؟", first)
        self.assertEqual((follow.name, follow.operation, follow.opened), ("نام دیگر", "list", True))
        self.assertIsNone(named_request("فرصت‌های باز چندتاست؟"))
        self.assertIsNone(named_request("تعداد تیکت‌های باز"))

    def test_both_roles_are_resolved_and_bound_without_literals(self):
        ids = ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"]
        labels = ["شرکت نیک‌کار", "آقای نيك كار"]
        cols = {"account": ("AccountId", "Name"), "incident": ("OwnerId", "OwnerIdName")}
        catalog = SimpleNamespace(sources={k: dict(schema="dbo", table=k.title(), columns=v) for k,v in cols.items()})
        calls = []

        def reader(query, sources, timeout, limit):
            from app.sql.safety import validate_select

            calls.append(query)
            self.assertEqual(sources, ("account", "incident"))
            self.assertEqual(validate_select(query.sql), query.sql)
            return Result(["Source","CandidateId","CandidateName"],
                          [[source, ids[i], labels[i]] for i, source in enumerate(sources)])

        found, incomplete = candidates(named_request("تیکت‌های کارشناس نيك كار"), catalog,
                                       {"account": 1}, reader)
        self.assertFalse(incomplete)
        self.assertEqual([x.role for x in found], ["customer", "owner"])
        self.assertEqual([normalize_name(x.name) for x in found], ["نیککار", "نیککار"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0].params), 2)
        self.assertTrue(all("LIKE ?" in q.sql and "نیککار" not in q.sql for q in calls))
