from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock, patch

from app.text2sql.display_labels import display_table
from app.text2sql.entity_display import presentation
from app.text2sql.entity_scope import guarded_names
from app.text2sql.entity_names import person_name
from app.text2sql.reader import Result
from app.core.request_lifetime import Lifetime, TurnEnded, active_lifetime, cancel_cursor, current
from app.text2sql.service import Service, StopTurn
from app.text2sql.understanding import NameHint
from app.text2sql.understood_engine import UnderstoodEngine, public_guidance, require_contact_identity, validate_declared_names, selected_fields, verify_invoice_extreme
from app.text2sql.validation import InvalidQuery, Query


def request(**changes):
    return SimpleNamespace(**{"source": "incident", "state": "", "period": "", "names": [],
                              "entity_text": "", **changes})


class EntityScopeTest(TestCase):
    def test_omitted_entity_stays_required_for_both_count_and_list(self):
        for question in ("تیکت‌های ملک", "تعداد تیکت های ملک"):
            names = guarded_names(question, request())
            self.assertEqual([name.literal for name in names], ["ملک"])

    def test_only_names_declared_by_the_model_are_validated(self):
        validate_declared_names(request(), "How many invoices exist?")
        with self.assertRaisesRegex(StopTurn, "entity_name"):
            validate_declared_names(request(entity_text="Customer"), "Customer tickets")
        with self.assertRaisesRegex(StopTurn, "entity_name"):
            validate_declared_names(request(names=[
                NameHint(literal="Invented", corrected="Invented", role="unknown")
            ]), "Customer tickets")

    def test_generic_ticket_words_do_not_become_entity(self):
        for question in ("تعداد تیکت های باز چند تاست؟", "۵ مشتری برتر از نظر تیکت کدامند؟",
                         "لیست تیکت‌هایی که باز هستند را نشان بده"):
            self.assertEqual(guarded_names(question, request()), [])

    def test_typed_selection_binds_the_pending_identity_by_model_ordinal(self):
        engine = Mock(spec=UnderstoodEngine)
        pending = SimpleNamespace(options={"a": "identity A", "b": "identity B"})
        session = SimpleNamespace(understood_pending=pending)
        plan = SimpleNamespace(ordinal=2)
        UnderstoodEngine._choose(engine, None, None, plan, session, {}, None)
        self.assertEqual(engine._use_candidate.call_args.args[3], "identity B")
        plan.ordinal = 3
        UnderstoodEngine._choose(engine, None, None, plan, session, {}, None)
        engine._choices.assert_called_once_with({}, pending)

    def test_titles_lookup_person_roles_and_keep_grounded_surname(self):
        for title in ("خانم", "آقای", "مهندس", "دکتر"):
            hint = NameHint(literal=f"{title} رضایی", corrected="اسم حدسی رضایی", role="unknown")
            self.assertEqual(person_name(hint, hint.literal), ("رضایی", ("incident", "contact")))
        hint = NameHint(literal="رضایی", corrected="رضایی", role="owner")
        self.assertEqual(person_name(hint, "تیکت کارشناس رضایی"), ("رضایی", ("incident",)))


class ContactIdentityTest(TestCase):
    def test_contact_record_requires_server_bound_contact_key(self):
        spec = {"key": "ContactId"}
        with self.assertRaisesRegex(StopTurn, "entity_name"):
            require_contact_identity("contact", "list", (), spec)
        require_contact_identity("contact", "count", (), spec)
        require_contact_identity("contact", "list", (
            SimpleNamespace(column="ContactId", name="subject_id", op="="),), spec)


class OpportunityDisplayTest(TestCase):
    def test_estimate_does_not_infer_a_currency(self):
        table = {"columns": ["Name", "EstimatedValue"], "rows": [["Example", 100]]}
        self.assertEqual(presentation(table, source="opportunity")["columns"], ["نام فرصت", "مبلغ تخمینی"])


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


class InvoiceExtremeTest(TestCase):
    def test_amount_extreme_requires_a_nonnull_row_with_stable_order(self):
        request = SimpleNamespace(metric="max")
        spec = {"key": "InvoiceId"}
        sql = ("SELECT TOP 1 InvoiceNumber, TotalAmount FROM dbo.InvoiceBase WHERE TotalAmount IS NOT NULL "
               "ORDER BY TotalAmount DESC, InvoiceId DESC")
        verify_invoice_extreme(Query(sql, (), ()), request, spec)
        for proposal in (sql.replace(", InvoiceId DESC", ""), sql.replace("WHERE TotalAmount IS NOT NULL ", "")):
            with self.assertRaises(InvalidQuery):
                verify_invoice_extreme(Query(proposal, (), ()), request, spec)


class CancellationTest(TestCase):
    def test_cancelled_turn_releases_only_its_conversation(self):
        started, stopped = Event(), Event()

        class TestService(Service):
            model_first = True

            def _turn(self, principal, question, session, choice, trace, selection, **kwargs):
                if question == "waiting":
                    started.set()
                    current().wait(10)
                return self._reply(trace, "done", session)

        principal = SimpleNamespace(organization_id="org", user_id="owner", auth_source="local_owner_session")
        with TemporaryDirectory() as path, ThreadPoolExecutor() as pool:
            service = TestService(SimpleNamespace(environment="fixture"), None, SimpleNamespace(live=False),
                                  None, Path(path) / "audit.jsonl")
            first = pool.submit(service.turn, principal, "waiting", None, None, conversation_id="first",
                                is_current=lambda: not stopped.is_set())
            self.assertTrue(started.wait(2))
            other = service.turn(principal, "other", None, None, conversation_id="other")
            self.assertEqual(other["code"], "done")
            stopped.set()
            retry = service.turn(principal, "retry", None, None, conversation_id="first")
            self.assertEqual(retry["code"], "done")
            self.assertEqual(first.result(timeout=2)["code"], "cancelled")
            self.assertEqual(service._active_turns, {})

    def test_local_turn_ignores_even_an_expired_outer_deadline_but_can_cancel(self):
        stop = Event()
        lifetime = Lifetime(lambda: not stop.is_set(), deadline=monotonic() - 1, local=True)
        self.assertEqual(lifetime.remaining(), float("inf"))
        stop.set()
        self.assertEqual(lifetime.reason(), "cancelled")

    def test_cursor_cancel_and_deadline_are_propagated(self):
        stopped, cancelled = Event(), Event()
        cursor = SimpleNamespace(cancel=cancelled.set)
        with active_lifetime(Lifetime(lambda: not stopped.is_set())):
            with self.assertRaisesRegex(TurnEnded, "cancelled"):
                with cancel_cursor(cursor):
                    stopped.set()
                    self.assertTrue(cancelled.wait(2))
        with self.assertRaisesRegex(TurnEnded, "model_timeout"):
            Lifetime(deadline=monotonic() - 1).check()
