"""Offline safety and acceptance tests for the 18006 composition."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI
import httpx
from sqlglot import exp, parse_one

from app.core.auth import Principal, get_authorized_principal
from app.core.config import Settings
from app.providers.base import ModelResponse
from app.sql_agent.catalog import PersonalSqlGrant
from app.text2sql.catalog import load_installation
from app.text2sql.fixture import ALPHA, BETA, FixtureModel, FixtureReader, PHONES
from app.text2sql.ledger import BudgetError, Ledger, LIMITS
from app.text2sql.metadata import write_fixture_inventory
from app.text2sql.provider import LocalModel
from app.text2sql.reader import LiveReader, ReadError, Result, company_query
from app.text2sql.routes import install, ORIGIN
from app.text2sql.service import Service
from app.text2sql.validation import InvalidQuery, Query, compile_query

CATALOG = Path(__file__).parent / "app/text2sql/installations/fixture.json"
ALL = ["account", "contact", "incident", "opportunity", "invoice"]
TEST_PRINCIPAL = Principal("tester", "fixture", "synthetic_identity")


class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_installation(CATALOG, environment="fixture")

    def compile(self, raw, values=None, **kwargs):
        return compile_query(raw, values or {}, self.catalog, ALL, **kwargs)

    def test_adversarial_statements(self):
        # Validate locally only. None of these texts is sent to a database.
        rejected = {
            "write": "DELETE FROM dbo.Account",
            "merge": "MERGE dbo.Account AS a USING dbo.Contact AS c ON a.AccountId=c.ContactId WHEN MATCHED THEN DELETE",
            "ddl": "CREATE TABLE example (Id INT)",
            "exec": "EXEC example",
            "into": "SELECT a.Name INTO example FROM dbo.Account a",
            "two": "SELECT a.Name FROM dbo.Account a; SELECT c.FullName FROM dbo.Contact c",
            "trailing separator": "SELECT a.Name FROM dbo.Account a;",
            "line comment": "SELECT a.Name FROM dbo.Account a -- comment",
            "block comment": "SELECT /* comment */ a.Name FROM dbo.Account a",
            "other table": "SELECT s.Name FROM dbo.SystemUser s",
            "other column": "SELECT a.CreditLimit FROM dbo.Account a",
            "annotation": "SELECT a.ObjectId FROM dbo.Annotation a",
            "annotationbase": "SELECT a.ObjectId FROM dbo.AnnotationBase a",
            "document": "SELECT i.DocumentBody FROM dbo.Incident i",
            "description": "SELECT i.Description FROM dbo.Incident i",
            "cross database": "SELECT a.Name FROM OtherDB.dbo.Account a",
            "other schema": "SELECT a.Name FROM staging.Account a",
            "bad join": "SELECT a.Name FROM dbo.Account a JOIN dbo.Contact c ON a.AccountId=c.ContactId",
            "cross join": "SELECT a.Name FROM dbo.Account a CROSS JOIN dbo.Contact c",
            "missing discriminator": "SELECT a.Name FROM dbo.Account a JOIN dbo.Contact c ON a.AccountId=c.ParentCustomerId",
            "optional discriminator": "SELECT a.Name FROM dbo.Account a JOIN dbo.Contact c ON a.AccountId=c.ParentCustomerId OR c.ParentCustomerIdType=1",
            "wrong join scope": "SELECT a.Name FROM dbo.Account a RIGHT JOIN dbo.Contact c ON a.AccountId=c.ParentCustomerId AND c.ParentCustomerIdType=1",
            "system function": "SELECT DB_NAME() AS Db FROM dbo.Account",
            "wait": "WAITFOR DELAY '00:00:01'",
            "declare": "DECLARE @v int",
            "remote source": "SELECT x.Name FROM OPENQUERY(source, 'SELECT Name FROM T') x",
            "rowset source": "SELECT x.Name FROM OPENROWSET('provider', 'connection', 'query') x",
            "hint": "SELECT a.Name FROM dbo.Account a WITH (NOLOCK)",
            "xml": "SELECT a.Name FROM dbo.Account a FOR XML AUTO",
            "star": "SELECT a.* FROM dbo.Account a",
            "literal": "SELECT a.Name FROM dbo.Account a WHERE a.Name = N'example'",
            "anonymous parameter": "SELECT a.Name FROM dbo.Account a WHERE a.Name = ?",
            "reserved parameter": "SELECT a.Name FROM dbo.Account a WHERE a.AccountId = :company_id",
            "limit ties": "SELECT TOP 10 WITH TIES a.Name FROM dbo.Account a ORDER BY a.Name",
            "offset": "SELECT a.Name FROM dbo.Account a ORDER BY a.Name OFFSET 20 ROWS",
            "recursive cte": "WITH q AS (SELECT q.Name FROM q) SELECT q.Name FROM q",
            "inside cap": "WITH q AS (SELECT TOP 9 a.Name FROM dbo.Account a) SELECT COUNT(*) AS n FROM q",
            "subquery": "SELECT a.Name FROM dbo.Account a WHERE a.AccountId IN (SELECT c.ParentCustomerId FROM dbo.Contact c)",
            "duplicate alias": "SELECT a.Name AS Val, a.AccountId AS Val FROM dbo.Account a",
            "union": "SELECT a.Name FROM dbo.Account a UNION SELECT c.FullName FROM dbo.Contact c",
        }
        for label, sql in rejected.items():
            with self.subTest(label=label), self.assertRaises(InvalidQuery):
                self.compile(sql)

    def test_missing_limit_is_bounded_and_large_top_is_clamped(self):
        for top in ("", "TOP 1000 "):
            with self.subTest(top=top):
                q = self.compile(f"SELECT {top}a.Name FROM dbo.Account a")
                self.assertEqual(parse_one(q.sql, read="tsql").args["limit"].expression.this, "200")

    def test_aggregation_keeps_all_inputs_in_cte_and_scalar_select(self):
        scalar = self.compile("SELECT COUNT_BIG(*) AS n FROM dbo.Account")
        cte = self.compile("WITH q AS (SELECT a.Name FROM dbo.Account a) SELECT COUNT(*) AS n FROM q")
        grouped = self.compile("SELECT a.StateCode, COUNT(*) AS n FROM dbo.Account a GROUP BY a.StateCode")
        self.assertNotIn("TOP", scalar.sql)
        self.assertNotIn("TOP", cte.sql)
        self.assertIn("TOP 200", grouped.sql)
        self.assertIsInstance(parse_one(cte.sql, read="tsql").args["with_"], exp.With)
        with patch("app.text2sql.fixture.ROWS", {"Account": [(str(i), str(i), 0, None, None, None, None)
                    for i in range(301)]}):
            accounts_only = replace(self.catalog, sources={"account": self.catalog.sources["account"]})
            reader = FixtureReader(accounts_only)
            self.assertEqual(reader.execute(cte, "test").rows, [[301]])
            self.assertEqual(len(reader.execute(self.compile("SELECT a.Name FROM dbo.Account a"), "test").rows), 200)

    def test_bound_parameters_follow_rendered_order_and_remain_values(self):
        value = "sample'; DELETE FROM example"
        q = self.compile("SELECT a.Name FROM dbo.Account a WHERE a.Name=:p2 OR a.Name=:p1 OR a.Name=:p2",
                         {"p1": "safe", "p2": value})
        self.assertEqual(q.params, (value, "safe", value))
        self.assertEqual(q.names, ("p2", "p1", "p2"))
        self.assertNotIn(value, q.sql)
        self.assertEqual(q.sql.count("?"), 3)
        self.assertEqual(FixtureReader(self.catalog).execute(q, "test").rows, [])

    def test_missing_or_extra_parameter_rejected(self):
        for values in ({}, {"p1": "name", "p2": 0}, {"p1": ["name"]}, {"p1": float("inf")}):
            with self.subTest(values=values), self.assertRaises(InvalidQuery):
                self.compile("SELECT a.Name FROM dbo.Account a WHERE a.Name=:p1", values)

    def test_selection_is_the_execution_allowlist(self):
        with self.assertRaises(InvalidQuery):
            compile_query("SELECT i.TicketNumber FROM dbo.Incident i", {}, self.catalog, ["account"])

    def test_company_filter_is_mandatory_even_with_or(self):
        q = self.compile("SELECT a.Name FROM dbo.Account a WHERE a.StateCode=:p1 OR a.StateCode=:p2",
                         {"p1": 0, "p2": 1}, company_id=ALPHA)
        self.assertEqual(q.params, (0, 1, ALPHA))
        self.assertEqual(FixtureReader(self.catalog).execute(q, "test").rows, [["شرکت نمونه آلفا"]])

    def test_phone_contract_preserves_company_without_contacts(self):
        reader = FixtureReader(self.catalog)
        query = self.compile(PHONES, company_id="80000000-0000-0000-0000-000000000003", purpose="company_phones")
        self.assertEqual(reader.execute(query, "test").rows, [[None] * 9])
        for sql in (PHONES.replace("LEFT JOIN", "JOIN"), PHONES.replace("SELECT ", "SELECT TOP 1 ", 1),
                    PHONES.replace("a.Fax AS CompanyFax, ", ""), PHONES + " AND c.FullName=:p1"):
            with self.subTest(sql=sql), self.assertRaises(InvalidQuery):
                self.compile(sql, {"p1": "filter"} if ":p1" in sql else {}, company_id=ALPHA, purpose="company_phones")

    def test_company_search_normalization_and_wildcards(self):
        from app.sql_agent.company_resolution import rank_company_candidates

        query, _ = company_query(self.catalog, name="شركت‌  نمونه بتا")
        reader = FixtureReader(self.catalog)
        self.assertEqual(rank_company_candidates("نمونه بتا", reader.execute(query, "test").rows),
                         [(BETA, "شرکت نمونه بتا")])
        query, _ = company_query(self.catalog, name="%_")
        self.assertEqual(reader.execute(query, "test").rows, [])
        self.assertEqual(query.params, ("%[_]%", "%[%]%"))

    def test_company_matching_preserves_tier_and_ambiguity(self):
        from app.sql_agent.company_resolution import rank_company_candidates

        rows = [(1, "شرکت‌ نیکا"), (2, "نیکان"), (3, "نیکان شرق"), (4, "شرکت نیکان غرب")]
        self.assertEqual(rank_company_candidates("شركت‌ نيكان", rows), [rows[1]])
        self.assertEqual(rank_company_candidates("نیکان", rows[2:]), rows[2:])
        self.assertEqual(rank_company_candidates("نیکانق", rows), [rows[1]])
        self.assertEqual(rank_company_candidates("نیکون", rows), [rows[1]])
        self.assertEqual(rank_company_candidates("ناشناس", rows), [])

    def test_prepared_account_lookup_uses_shared_reader_candidate_contract(self):
        from types import SimpleNamespace
        from app.sql_agent.executor import CatalogIncidentSqlService
        from app.sql_agent.validator import validate_and_bound

        prepared = object.__new__(CatalogIncidentSqlService)
        prepared._snapshot = self.catalog.snapshot(("account",))
        prepared._settings = SimpleNamespace(sql_agent_max_rows=200)
        prepared._mapping = lambda _: ("account", "[dbo].[Account]", {})
        fixture = FixtureReader(self.catalog)

        def execute(sql, params, entity, limit):
            from app.text2sql.validation import Query

            self.assertEqual(entity, "account")
            bounded = validate_and_bound(sql, snapshot=prepared._snapshot, max_rows=limit)
            self.assertNotIn("نمونه", bounded)
            reply = fixture.execute(Query(bounded, params, ("company_pattern",) * len(params)), "test")
            return [dict(zip(reply.columns, row)) for row in reply.rows], {"truncated": reply.capped}

        prepared._execute = execute
        self.assertEqual(prepared._lookup_account_name("شرکت نمونه بتق")[0], (BETA, "شرکت نمونه بتا"))
        self.assertEqual(prepared._lookup_account_name("نمونه")[1]["resolution"], "customer_ambiguous")

    def test_inventory_does_not_approve_sources(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "metadata.json"
            write_fixture_inventory(CATALOG, output)
            inventory = json.loads(output.read_text(encoding="utf-8"))
        self.assertFalse(inventory["execution_approved"])
        self.assertEqual(inventory["sources"]["dbo.Account"]["keys"], [{"column": "AccountId", "ordinal": 1}])
        self.assertEqual(inventory["sources"]["dbo.Contact"]["foreign_keys"], [])


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.catalog = load_installation(CATALOG, environment="fixture")
        self.ledger = Ledger(self.path / "budget.sqlite3")
        self.ledger.provision()
        self.reader = FixtureReader(self.catalog)
        self.model = FixtureModel()
        self.service = Service(self.catalog, self.model, self.reader, self.ledger, self.path / "turns.jsonl")

    def turn(self, question, session=None, choice=None, principal=TEST_PRINCIPAL):
        return self.service.turn(principal, question, session, choice)

    def test_fixture_results_against_expected_rows(self):
        expected = {
            "شماره‌های شرکت نمونه آلفا": [["021-00000001", None, None, "021-00000009",
                 "مخاطب آزمایشی آلفا", "021-00000011", None, None, "0900-000-0001"]],
            "مخاطب‌های شرکت نمونه آلفا": [["مخاطب آزمایشی آلفا"]],
            "فاکتورهای شرکت نمونه آلفا": [["FIX-INV-1", 2000], ["FIX-INV-3", 3000]],
            "مشتری فعال را نشان بده": [["شرکت نمونه آلفا", 0], ["شرکت نمونه بتا", 0]],
            "بیشترین تیکت را کدام شرکت دارد؟": [["شرکت نمونه آلفا", 2]],
        }
        for question, rows in expected.items():
            with self.subTest(question=question):
                reply = self.turn(question)
                self.assertEqual(reply["code"], "done", reply)
                self.assertEqual(reply["table"]["rows"], rows)
                self.assertEqual(reply["environment"], "fixture")
        self.assertEqual(self.ledger.usage(), {"sql": 0, "provider": 0})

    def test_ambiguous_company_requires_choice_and_follows_context(self):
        with patch.object(self.reader, "execute", wraps=self.reader.execute) as reader:
            first = self.turn("مخاطب‌های شرکت نمونه")
            self.assertEqual(first["code"], "company_choose", first)
            self.assertEqual(len(first["choices"]), 2)
            self.assertEqual([c.kwargs["stage"] for c in reader.call_args_list], ["company_lookup"])
            session = first["session_id"]
            choice = next(c for c in first["choices"] if "بتا" in c["label"])["id"]
            denied = self.turn(None, session, choice, Principal("other", "fixture", "synthetic_identity"))
            self.assertEqual(denied["code"], "session")
            chosen = self.turn(None, session, choice)
            self.assertEqual(chosen["table"]["rows"], [["مخاطب آزمایشی بتا"]])
            follow = self.turn("فاکتورهای این شرکت", session)
            self.assertEqual(follow["table"]["rows"], [["FIX-INV-2", 4500]])
            self.assertEqual([c.kwargs.get("stage", "query") for c in reader.call_args_list],
                             ["company_lookup", "company_recheck", "query", "company_recheck", "query"])
            self.assertEqual(self.turn("فاکتورهای این شرکت")["code"], "company_context")

    def test_recheck_failure_does_not_use_cached_company(self):
        first = self.turn("مخاطب‌های شرکت آلفا")
        with patch.object(self.reader, "execute", return_value=Result(["AccountId", "Name"], [])) as reader:
            follow = self.turn("فاکتورهای این شرکت", first["session_id"])
            self.assertEqual(follow["code"], "company_unavailable")
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(reader.call_args.kwargs["stage"], "company_recheck")

    def test_named_followup_replays_pending_question_once(self):
        first = self.turn("فاکتورهای این شرکت")
        self.assertEqual(first["code"], "company_context")
        resumed = self.turn("شرکت نمونه بتا", first["session_id"])
        self.assertEqual(resumed["table"]["rows"], [["FIX-INV-2", 4500]])
        self.assertIn("شرکت نمونه بتا", resumed["answer"])
        first = self.turn("فاکتورهای این شرکت")
        second = self.turn("مشتری فعال را نشان بده", first["session_id"])
        self.assertEqual(second["code"], "done")
        state = self.service.sessions[first["session_id"]]
        self.assertEqual(state.question, "")

    def test_main_chat_pending_only_accepts_next_name_or_option(self):
        from app.sql_agent.pending_company import consume

        pending = dict(turn=4, question="جمع فاکتورهای این شرکت چنده؟", options=["نام اول", "نام دوم"])
        self.assertIn("جمع فاکتورهای", consume(pending, 5, "شرکت نمونه بتا"))
        self.assertIn("نام دوم", consume(pending, 5, "گزینه ۲"))
        self.assertIsNone(consume(pending, 6, "شرکت نمونه بتا"))
        self.assertIsNone(consume(pending, 5, "تیکت باز چند تاست؟"))
        retry = dict(pending, turn=5, retry_message="شرکت نمونه بتا")
        self.assertIsNotNone(consume(retry, 6, "شرکت نمونه بتا"))
        self.assertIsNone(consume(retry, 6, "شرکت دیگر"))

    def test_no_broadening_after_context(self):
        session = self.turn("مخاطب‌های شرکت آلفا")["session_id"]
        self.assertEqual(self.turn("بیشترین مبلغ فاکتور", session)["code"], "company_context")
        self.assertEqual(self.turn("بیشترین مبلغ فاکتور در کل", session)["table"]["rows"], [[4500]])

    def test_unconfirmed_timezone_stops_before_sql(self):
        with patch.object(self.reader, "execute") as execute:
            self.assertEqual(self.turn("تعداد تیکت‌های این ماه شمسی")["code"], "date_basis")
            execute.assert_not_called()

    def test_repair_once_and_no_rows_or_parameters_in_prompt_or_audit(self):
        attempts = []
        def generate(payload, stage, request_id):
            attempts.append((stage, payload))
            if stage == "generate":
                return ModelResponse(json.dumps({"sql": "DELETE FROM dbo.Account", "parameters": {}, "reason": None}))
            return self.model.generate(payload, stage, request_id)
        self.service.model = SimpleNamespace(generate=generate)
        reply = self.turn("مخاطب‌های شرکت آلفا")
        self.assertEqual(reply["code"], "done", reply)
        self.assertEqual([stage for stage, _ in attempts], ["plan", "generate", "repair"])
        prompt = json.dumps(attempts, ensure_ascii=False)
        self.assertNotIn(ALPHA, prompt)
        self.assertNotIn("مخاطب آزمایشی آلفا", prompt)
        self.assertNotIn("InvoiceBase", json.dumps(attempts[-1][1]["catalog"]))
        trace = json.loads((self.path / "turns.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(trace["model_calls"], 3)
        self.assertEqual(trace["sql_attempts"][-1]["parameters"], [{"name": "company_id", "type": "str"}])
        self.assertNotIn(ALPHA, json.dumps(trace))
        self.assertNotIn("DELETE", json.dumps(trace))

    def test_two_execution_failures_stop_and_connection_is_not_repaired(self):
        for code, calls in (("execution", 2), ("connection", 1), ("permission", 1), ("timeout", 1)):
            with self.subTest(code=code), patch.object(self.reader, "execute", side_effect=ReadError(code)) as execute:
                reply = self.turn("مشتری فعال را نشان بده")
                self.assertEqual(reply["code"], code)
                self.assertEqual(execute.call_count, calls)

    def test_budget_categories_are_not_permissions(self):
        for code in ("budget_exhausted", "budget_unavailable"):
            with self.subTest(code=code), patch.object(self.model, "generate", side_effect=BudgetError(code)):
                reply = self.turn("مشتری فعال را نشان بده")
                self.assertEqual(reply["code"], code)
                self.assertIn("بودجه" if code.endswith("unavailable") else "سقف", reply["answer"])

    def test_live_grant_is_required_and_rechecked(self):
        install_live = replace(self.catalog, environment="live")
        self.reader.live = True
        authorization = Mock(return_value=False)
        service = Service(install_live, self.model, self.reader, self.ledger, self.path / "live-stub.jsonl",
                          authorization_check=authorization)
        class TestOperator(Principal):
            sql_grant = PersonalSqlGrant(install_live.database, install_live.name,
                tuple((f"{s['schema']}.{s['table']}", tuple(s["columns"])) for s in install_live.sources.values()),
                datetime.now(timezone.utc) + timedelta(minutes=5))
        operator = TestOperator("tester", "luna")
        self.assertEqual(service.turn(TEST_PRINCIPAL, "مشتری فعال را نشان بده", None, None)["code"], "permission")
        self.assertEqual(service.turn(operator, "مشتری فعال را نشان بده", None, None)["code"], "permission")
        authorization.side_effect = [True, True, False]
        with patch.object(self.reader, "execute", wraps=self.reader.execute) as reader:
            result = service.turn(operator, "مشتری فعال را نشان بده", None, None)
            self.assertEqual(result["code"], "permission")
            self.assertNotIn("table", result)
            reader.assert_called_once()

    def test_http_gates_server_client_and_origin(self):
        async def check():
            app = FastAPI()
            app.dependency_overrides[get_authorized_principal] = lambda: TEST_PRINCIPAL
            settings = SimpleNamespace(text2sql_enabled=False)
            install(app, settings, self.service)

            @app.post("/api/chat")
            def legacy():
                return {"path": "legacy"}

            transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 12345))
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN, headers={"origin": ORIGIN}) as client:
                data = {"enabled": True, "question": "مشتری فعال را نشان بده"}
                self.assertEqual((await client.post("/api/text2sql", json=data)).status_code, 404)
                self.assertEqual((await client.post("/api/chat", json=data)).json(), {"path": "legacy"})
                settings.text2sql_enabled = True
                self.assertEqual((await client.post("/api/text2sql", json={**data, "enabled": False})).status_code, 404)
                self.assertEqual((await client.post("/api/text2sql", json=data, headers={"origin": "http://other"})).status_code, 403)
                result = await client.post("/api/text2sql", json=data)
                self.assertEqual(result.json()["table"]["rows"], [["شرکت نمونه آلفا", 0], ["شرکت نمونه بتا", 0]])
        asyncio.run(check())


class BudgetTests(unittest.TestCase):
    def test_persistence_isolation_concurrency_and_caps(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "18006.sqlite3"
            ledger = Ledger(path)
            other = Ledger(Path(folder) / "other.sqlite3")
            with self.assertRaises(BudgetError):
                ledger.usage()
            ledger.provision()
            other.provision()
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda _: Ledger(path).reserve("sql", "test", str(uuid4())), range(20)))
            self.assertEqual(ledger.usage(), {"sql": 20, "provider": 0})
            self.assertEqual(other.usage(), {"sql": 0, "provider": 0})
            with self.assertRaises(FileExistsError):
                ledger.provision()
            conn = sqlite3.connect(path)
            with conn:
                conn.executemany("UPDATE quota SET used=? WHERE kind=?", [(n, k) for k, n in LIMITS.items()])
            conn.close()
            for kind in LIMITS:
                with self.subTest(kind=kind), self.assertRaisesRegex(BudgetError, "budget_exhausted"):
                    ledger.reserve(kind, "test", "r")

    def test_local_provider_reserves_before_one_http_attempt(self):
        with TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder) / "budget.sqlite3")
            ledger.provision()
            model = LocalModel("existing-fixture-model", ledger)
            http = Mock()
            http.post.return_value.json.return_value = {
                "message": {"content": "{}"}, "prompt_eval_count": 4, "eval_count": 2,
            }
            with patch("app.text2sql.provider.httpx.Client") as factory:
                factory.return_value.__enter__.return_value = http
                result = model.generate({"question": "fixture"}, "plan", "request")
            self.assertEqual(ledger.usage()["provider"], 1)
            self.assertEqual(http.post.call_count, 1)
            self.assertEqual(result.usage["total_tokens"], 6)

    def test_live_reader_counts_preflight_and_data_without_native_connection(self):
        with TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder) / "budget.sqlite3")
            ledger.provision()
            reader = LiveReader(Settings(_env_file=None, sql_agent_readonly_dsn="test double"), ledger,
                                load_installation(CATALOG, environment="fixture"))
            cursor = Mock(description=[("Name",)], **{"fetchmany.return_value": [("fixture",)]})
            conn = Mock(**{"cursor.return_value": cursor})

            def verify(connection, *args, **kwargs):
                cursor = connection.cursor()
                try:
                    cursor.execute("SELECT 1")
                finally:
                    cursor.close()

            with patch("pyodbc.connect", return_value=conn) as connect, \
                    patch("app.text2sql.reader.verify_execution_connection", side_effect=verify), \
                    patch("app.text2sql.reader.verify_owner_readonly_surface", side_effect=verify):
                q = Query("SELECT TOP 1 [Name] FROM [dbo].[Account] WHERE [Name] = ?", ("fixture",), ("p1",))
                result = reader.execute(q, "request")
            self.assertEqual(result.rows, [["fixture"]])
            self.assertEqual(ledger.usage()["sql"], 3)
            self.assertTrue(connect.call_args.kwargs["readonly"])
            self.assertEqual(cursor.execute.call_args.args, (q.sql, q.params))
            self.assertLessEqual(conn.timeout, 30)


if __name__ == "__main__":
    unittest.main()
