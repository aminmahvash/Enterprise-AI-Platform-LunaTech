"""Offline contract for the existing owner session and both Text-to-SQL gates."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx

from app.core.auth import Principal
from app.core.config import Settings
from app.providers.base import ModelResponse, ModelServiceError
from app.sql_agent.catalog import ActiveSourcesSnapshot, PersonalSqlGrant
from app.sql_agent.owner_provider import OwnerProviderFactory
from app.sql_agent.owner_session import create_session_app
from app.sql_agent.trace import before_native_send, external_model_attempt, native_send
from app.text2sql.catalog import bind_owner_installation, load_installation
from app.text2sql.ledger import BudgetError, Ledger, open_wire_ledger
from app.text2sql.live import CATALOG, install_live
from app.text2sql.validation import InvalidQuery, compile_query

ORIGIN = "http://127.0.0.1:18004"
GROQ = dict(id="primary", model="openai/gpt-oss-120b", provider="custom", base_url="https://api.groq.com/openai/v1")
GEMINI = dict(id="gemini", model="gemini-3.5-flash-lite", provider="gemini",
              base_url="https://generativelanguage.googleapis.com")
ASK = dict(enabled=True, provider_mode="gemini", model=GEMINI["model"], question="تعداد شرکت‌ها")


@dataclass(frozen=True)
class Owner(Principal):
    sql_grant: object = None


def approved_catalog(*, description=False):
    draft = load_installation(CATALOG, environment="live")
    physical = {}
    for name, spec in draft.sources.items():
        columns = list(spec["columns"])
        if name == "account":
            columns = [c for c in columns if c not in ("IndustryCode", "WebSiteURL", "CustomerTypeCode")]
            if not description:
                columns.remove("Description")
        physical[name] = dict(schema=spec["schema"], physical_name=spec["table"], columns=columns,
                              metadata_status="verified_visible_metadata")
    rels = [dict(edge) for edge in draft.relationships]
    for edge in rels:
        if edge["name"] == "incident_customer_account":
            edge["polymorphic"] = dict(edge["polymorphic"], to_type_value="1")
    snapshot = ActiveSourcesSnapshot(physical, tuple(rels), "bound-owner-v1")
    expiry = datetime.now(timezone.utc) + timedelta(minutes=20)
    grant = PersonalSqlGrant(draft.database, snapshot.catalog_version,
        tuple((f"{s['schema']}.{s['physical_name']}", tuple(s["columns"])) for s in physical.values()), expiry)
    return draft, snapshot, Owner("fixture", "offline", "local_owner_session", grant)


class FakeReader:
    def __init__(self):
        self.sent = []
        self.ready = True

    def data_ready(self):
        return self.ready

    def exec_readonly(self, sql, params, *, max_rows, timeout):
        before_native_send()
        native_send(sql, params)
        self.sent.append((sql, params, max_rows, timeout))
        if "Description" in sql:
            return dict(columns=["Note"], rows=[{"Note": "متن مجاز password=ExampleTestSecret"}], truncated=False)
        return dict(columns=["AccountCount"], rows=[{"AccountCount": 9}], truncated=False)


class FakeProviderFactory:
    def __init__(self):
        self.calls = []
        self.sql = "SELECT COUNT_BIG(*) AS AccountCount FROM dbo.Account"
        self.repaired_sql = None
        self.failures = []
        self.response = None

    def create_from_profile(self, profile):
        factory = self

        class Delegate:
            def generate(self, prompt, **kwargs):
                external_model_attempt(profile["provider"], profile["model"])
                if factory.failures:
                    raise ModelServiceError(factory.failures.pop(0), "synthetic transient")
                doc = json.loads(prompt)
                factory.calls.append((profile["id"], doc, kwargs))
                sql = factory.repaired_sql if "repair" in doc and factory.repaired_sql else factory.sql
                result = dict(tables=["account"], sql=sql, params={}, answer_kind="value")
                return ModelResponse(json.dumps(factory.response or result), {"input_tokens": 12}, profile["provider"], profile["model"])

        return Delegate()


class WireTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.budget_folder = Path(temp.name) / "mission"
        self.fake = FakeProviderFactory()
        self.reader = FakeReader()
        self.authorize = Mock(return_value=True)
        self.enter = patch("app.sql_agent.owner_enrollment.protect_folder", side_effect=lambda p: p.mkdir())
        self.private = patch("app.sql_agent.owner_enrollment.private_acl")
        self.enter.start()
        self.private.start()
        self.addCleanup(self.enter.stop)
        self.addCleanup(self.private.stop)
        self.shared = patch("app.sql_agent.acceptance_budget._active_path", None)
        self.shared.start()
        self.addCleanup(self.shared.stop)

    def app(self, *, enabled=True, description=False, catalog_llm=True):
        _, snapshot, principal = approved_catalog(description=description)
        settings = Settings(_env_file=None, text2sql_enabled=enabled)
        policy = OwnerProviderFactory(settings, GROQ, factory=self.fake, profiles=(GEMINI,),
                                      catalog_llm=catalog_llm, authorization_check=self.authorize)
        container = SimpleNamespace(owner_profiles=[GROQ, GEMINI], owner_access_check=self.authorize)
        def configure(app):
            return install_live(app, settings, port=18004, principal=principal, snapshot=snapshot,
                                sql=self.reader, provider_policy=policy, authorization_check=self.authorize,
                                budget_folder=self.budget_folder)

        return create_session_app(settings, principal, container, GROQ, port=18004,
                                  expires_at=principal.sql_grant.expires_at, configure_text2sql=configure)

    def client(self, app):
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 12345))
        return httpx.AsyncClient(base_url=ORIGIN, transport=transport, headers={"origin": ORIGIN})

    async def enter_owner(self, app, client):
        token = app.state.owner_sessions.issue_bootstrap()
        response = await client.post("/api/local-owner/bootstrap", json={"bootstrap": token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])

    def test_flag_off_preserves_frozen_owner_surface(self):
        async def scenario():
            app = self.app(enabled=False)
            self.assertNotIn("/api/text2sql", {route.path for route in app.routes})
            async with self.client(app) as client:
                self.assertEqual((await client.post("/api/text2sql", json=ASK)).status_code, 401)
                await self.enter_owner(app, client)
                info = (await client.get("/api/local-pilot")).json()
                self.assertTrue(info["owner_session"])
                self.assertNotIn("capabilities", info)
                self.assertEqual(info["model"], GROQ["model"])
                self.assertEqual((await client.get("/api/chat/models")).status_code, 200)
                result = await client.post("/api/text2sql", json=ASK)
                self.assertEqual((result.status_code, result.json()["detail"]), (403, "Outside the local owner pilot"))
            self.assertFalse(self.budget_folder.exists())
            self.assertEqual(self.fake.calls, [])
            self.assertEqual(self.reader.sent, [])

        asyncio.run(scenario())

    def test_enabled_owner_route_dispatches_selected_model_and_counts_only_this_route(self):
        async def scenario():
            app = self.app()
            async with self.client(app) as client:
                no_session = await client.post("/api/text2sql", json=ASK)
                self.assertEqual(no_session.status_code, 401)
                await self.enter_owner(app, client)
                self.assertEqual((await client.get("/api/local-pilot")).json()["capabilities"], {"text2sql": True})
                bad_origin = await client.post("/api/text2sql", json=ASK, headers={"origin": "http://invalid"})
                self.assertEqual(bad_origin.status_code, 403)
                bad_forward = await client.post("/api/text2sql", json=ASK, headers={"x-forwarded-host": "127.0.0.1"})
                self.assertEqual(bad_forward.status_code, 403)
                client_off = await client.post("/api/text2sql", json={**ASK, "enabled": False})
                self.assertEqual(client_off.status_code, 404)
                bad_model = await client.post("/api/text2sql", json={**ASK, "model": "unknown"})
                self.assertEqual(bad_model.json()["code"], "model_selection")
                self.assertEqual(self.fake.calls, [])
                self.assertEqual(self.reader.sent, [])
                result = (await client.post("/api/text2sql", json=ASK)).json()
                self.assertEqual(result["code"], "done", result)
                self.assertEqual(result["table"]["rows"], [[9]])
                self.assertEqual(result["executed_model"], GEMINI["model"])
                self.assertEqual(result["executed_provider"], "gemini")
                self.assertEqual([call[0] for call in self.fake.calls], ["gemini"])
                self.assertEqual(self.reader.sent, [("SELECT COUNT_BIG(*) AS AccountCount FROM [dbo].Account", (), 200, 15)])
                self.assertNotIn("Annotation", str(self.fake.calls))
                external_model_attempt("local", "qwen-fixture")
                before_native_send()
                ledger = Ledger(self.budget_folder / "budget.sqlite3")
                self.assertEqual(ledger.usage(), {"sql": 1, "provider": 1})
                self.assertEqual(open_wire_ledger(self.budget_folder).usage(), ledger.usage())
                await client.post("/api/local-owner/logout", json={})
                self.assertEqual((await client.post("/api/text2sql", json=ASK)).status_code, 401)

        asyncio.run(scenario())

    def test_policy_and_revoke_reject_before_dispatch(self):
        async def scenario():
            for reason in ("model_selection", "revoked"):
                with self.subTest(reason=reason):
                    app = self.app(catalog_llm=reason != "model_selection")
                    async with self.client(app) as client:
                        await self.enter_owner(app, client)
                        if reason == "revoked":
                            self.authorize.side_effect = PermissionError("OWNER_ACCESS_REVOKED")
                            self.assertEqual((await client.post("/api/text2sql", json=ASK)).status_code, 403)
                            self.authorize.side_effect = None
                        else:
                            reply = (await client.post("/api/text2sql", json=ASK)).json()
                            self.assertEqual(reply["code"], reason, reply)
                    self.assertEqual(self.fake.calls, [])
                    self.assertEqual(self.reader.sent, [])
                    self.assertEqual(Ledger(self.budget_folder / "budget.sqlite3").usage(), {"sql": 0, "provider": 0})

        asyncio.run(scenario())

    def acceptance_turn(self, *, sql=0, provider=0, marker_status="active"):
        root = self.budget_folder.parent
        path = root / "acceptance-budget.json"
        path.write_text(json.dumps(dict(native_sql=sql, provider=provider, live_cycles=0,
                                        limits=dict(native_sql=360, provider=160, live_cycles=2),
                                        entries=[])), encoding="utf-8")
        marker = root / "LunaTech" / "sql-agent-acceptance-active.json"
        marker.parent.mkdir()
        marker.write_text(json.dumps(dict(status=marker_status, budget_path=str(path))), encoding="utf-8")

        async def scenario():
            with patch.dict(os.environ, LOCALAPPDATA=str(root), LUNATECH_ACCEPTANCE_BUDGET=str(path)), \
                    patch("app.sql_agent.acceptance_budget._active_path", str(path)):
                app = self.app()
                async with self.client(app) as client:
                    await self.enter_owner(app, client)
                    response = await client.post("/api/text2sql", json=ASK)
                    return response.json(), json.loads(path.read_text(encoding="utf-8"))

        return asyncio.run(scenario())

    def test_active_acceptance_ledger_counts_each_dispatch_once(self):
        reply, state = self.acceptance_turn(sql=4, provider=6)
        self.assertEqual(reply["code"], "done", reply)
        self.assertEqual((state["native_sql"], state["provider"]), (5, 7))
        self.assertEqual([e["kind"] for e in state["entries"]], ["provider", "native_sql"])
        self.assertEqual((len(self.reader.sent), len(self.fake.calls)), (1, 1))
        self.assertEqual(Ledger(self.budget_folder / "budget.sqlite3").usage(), {"sql": 0, "provider": 0})

    def test_provider_exhaustion_stops_before_dispatch(self):
        reply, state = self.acceptance_turn(provider=160)
        self.assertEqual(reply["code"], "budget_exhausted", reply)
        self.assertIn("سقف", reply["answer"])
        self.assertEqual(state["provider"], 160)
        self.assertEqual((self.reader.sent, self.fake.calls), ([], []))

    def test_sql_exhaustion_stops_before_reader_send(self):
        reply, state = self.acceptance_turn(sql=360)
        self.assertEqual(reply["code"], "budget_exhausted", reply)
        self.assertEqual((state["native_sql"], state["provider"]), (360, 1))
        self.assertEqual(self.reader.sent, [])

    def test_closed_marker_fails_without_falling_back(self):
        reply, state = self.acceptance_turn(marker_status="closed")
        self.assertEqual(reply["code"], "budget_unavailable", reply)
        self.assertEqual(state["entries"], [])
        self.assertEqual((self.reader.sent, self.fake.calls), ([], []))

    def test_missing_business_references_are_rejected_without_substitutes(self):
        async def scenario():
            app = self.app()
            async with self.client(app) as client:
                await self.enter_owner(app, client)
                for question, code in (
                    ("چند فرصت باز داریم؟", "reference_scope_unavailable"),
                    ("بزرگ‌ترین فرصت باز کدومه؟", "reference_scope_unavailable"),
                    ("بیشترین مبلغ فاکتور ریالی", "reference_scope_unavailable"),
                    ("مخاطب‌های یک شرکت", "reference_scope_unavailable"),
                    ("شماره‌های کامل شرکت", "phone_contract"),
                ):
                    with self.subTest(question=question):
                        result = (await client.post("/api/text2sql", json={**ASK, "question": question})).json()
                        self.assertEqual(result["code"], code, result)
                        self.assertNotIn("table", result)
                self.assertEqual((self.fake.calls, self.reader.sent), ([], []))

        asyncio.run(scenario())

    def test_ordinary_open_opportunity_never_uses_statuscode(self):
        from app.sql_agent.owner_tools import semantic_read

        _, snapshot, _ = approved_catalog()
        self.assertIn("StatusCode", snapshot.sources["opportunity"]["columns"])
        self.assertNotIn("StateCode", snapshot.sources["opportunity"]["columns"])
        for operation in ("count", "list"):
            executor = Mock()
            plan = dict(entity="opportunity", role="none", status="open", operation=operation)
            reply, _ = semantic_read(plan, {}, snapshot, Settings(_env_file=None), executor, "offline")
            self.assertEqual(reply["meta"]["reason"], "reference_scope_unavailable")
            self.assertFalse(reply["meta"]["query_executed"])
            executor.execute.assert_not_called()

    def test_primary_phone_only_uses_server_company_identity(self):
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        kwargs = dict(company_id="00000000-0000-0000-0000-000000000001", purpose="primary_phone")
        with self.assertRaises(InvalidQuery):
            compile_query("SELECT a.Telephone1 FROM dbo.Account a WHERE a.Name = :p1",
                          {"p1": "synthetic short name"}, bound, ["account"], **kwargs)
        query = compile_query("SELECT a.Telephone1 AS Phone FROM dbo.Account a",
                              {}, bound, ["account"], **kwargs)
        self.assertEqual(query.names, ("company_id",))
        self.assertIn("WHERE a.AccountId = ?", query.sql)

    def test_engine_parses_fenced_json_and_uses_only_named_binds(self):
        from app.text2sql.engine import compile_engine, first_object
        self.assertEqual(first_object('prefix {bad} ' + json.dumps({"sql": "SELECT"})), {"sql": "SELECT"})
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        query = compile_engine("SELECT a.Name FROM dbo.Account a WHERE a.Name = @target",
                               {"target": "synthetic"}, bound, ["account"], None, "query")
        self.assertEqual(query.params, ("synthetic",))
        with self.assertRaises(InvalidQuery):
            compile_engine("SELECT a.Name FROM dbo.Account a WHERE a.Name = @target",
                           {}, bound, ["account"], None, "query")

    def test_engine_repairs_once_using_the_same_approved_columns(self):
        async def scenario():
            app = self.app()
            async with self.client(app) as client:
                await self.enter_owner(app, client)
                self.fake.sql = "SELECT a.Nonexistent FROM dbo.Account a"
                self.fake.repaired_sql = "SELECT COUNT_BIG(*) AS AccountCount FROM dbo.Account"
                reply = (await client.post("/api/text2sql", json=ASK)).json()
                self.assertEqual(reply["code"], "done", reply)
                self.assertEqual(len(self.fake.calls), 2)
                repair = self.fake.calls[-1][1]
                self.assertEqual(set(repair["columns"]), {"account"})
                self.assertIn("Nonexistent", repair["repair"]["sql"])
                self.assertEqual(len(self.reader.sent), 1)
                self.fake.repaired_sql = None
                self.fake.calls.clear()
                self.reader.sent.clear()
                reply = (await client.post("/api/text2sql", json=ASK)).json()
                self.assertEqual(reply["code"], "validation", reply)
                self.assertEqual(len(self.fake.calls), 2)
                self.assertEqual(self.reader.sent, [])

        asyncio.run(scenario())

    def test_gemini_retry_is_metered_per_dispatch_without_fallback(self):
        self.fake.failures = ["GEMINI_SERVICE_ERROR", "GEMINI_TIMEOUT"]
        with patch("app.text2sql.live.sleep") as sleep:
            reply, state = self.acceptance_turn()
        self.assertEqual(reply["code"], "done", reply)
        self.assertEqual([call.args for call in sleep.call_args_list], [(2,), (5,)])
        self.assertEqual((state["native_sql"], state["provider"]), (1, 3))
        self.assertEqual([call[0] for call in self.fake.calls], ["gemini"])

    def test_private_excerpt_is_bounded_and_masks_secret_values(self):
        from app.providers.json_output import safe_model_excerpt
        value = safe_model_excerpt('{"password":"fixture-secret"}' + 'x' * 3000)
        self.assertEqual(len(value), 2000)
        self.assertNotIn("fixture-secret", value)

    def test_ranking_rejects_a_single_customer_type(self):
        from app.text2sql.engine import Engine, compile_engine
        draft, snapshot, owner = approved_catalog()
        snapshot = replace(snapshot, entity_codes={"account": 1, "contact": 2})
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        engine = Engine(bound, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        base = ("SELECT i.CustomerId, i.CustomerIdType, COUNT_BIG(i.IncidentId) AS N FROM dbo.Incident i "
                "WHERE {where} GROUP BY i.CustomerId, i.CustomerIdType")
        plan = {"sources": ["incident"], "kind": "list"}
        question = "مشتری‌هایی که بیشترین تیکت را دارند"
        query = compile_engine(base.format(where="i.CustomerIdType = @a"), {"a": 1},
                               bound, ["incident"], None, "query")
        with self.assertRaises(InvalidQuery):
            engine._verify_intent(question, query, plan)
        query = compile_engine(base.format(where="i.CustomerIdType IN (@a, @b)"), {"a": 1, "b": 2},
                               bound, ["incident"], None, "query")
        engine._verify_intent(question, query, plan)

    def test_highest_invoice_requires_one_known_currency(self):
        from app.text2sql.engine import Engine
        from app.text2sql.reader import Result
        from app.text2sql.service import StopTurn

        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        reader = Mock(live=True)
        reader.execute.return_value = Result(["TransactionCurrencyId"], [["x"], ["y"]], False)
        engine = Engine(bound, None, reader, Mock(), None, authorization_check=self.authorize)
        trace = {"sql_attempts": [], "request_id": "offline"}
        with self.assertRaises(StopTurn) as exc:
            engine._check_invoice_currency(owner, trace)
        self.assertEqual(exc.exception.code, "definition")
        reader.execute.assert_called_once()

    def test_display_labels_use_granted_columns_and_bound_guids(self):
        from app.text2sql.display_labels import display_catalog, display_table
        from app.text2sql.reader import Result
        from app.text2sql.validation import Query

        draft, snapshot, owner = approved_catalog()
        catalog = display_catalog(bind_owner_installation(draft, snapshot, owner.sql_grant), snapshot)
        reader = Mock()
        ident = "00000000-0000-0000-0000-000000000001"
        reader.execute.return_value = Result(["AccountId", "Name"], [[ident, "نام آزمایشی"]], False)
        query = Query("SELECT CustomerId AS id, CustomerIdType FROM dbo.Incident", (), ())
        data = Result(["id", "CustomerIdType"], [[ident, 1], [ident, 8]], False)
        result = display_table(query, data, catalog, owner, reader, {"request_id": "offline", "sql_attempts": []}, {"1": "account"})
        self.assertEqual(result["rows"], [["نام آزمایشی", 1], ["نام در دسترس نیست", 8]])
        self.assertEqual(reader.execute.call_args.args[0].params, (ident,))
        self.assertNotIn(ident, reader.execute.call_args.args[0].sql)

    def test_engine_bounded_top_and_default_order(self):
        from app.text2sql.engine import compile_engine
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        sql = "SELECT TOP (@cap) i.TicketNumber FROM dbo.Incident i WHERE i.StateCode = @state"
        args = (bound, ["incident"], None, "query")
        query = compile_engine(sql, {"cap": 5, "state": 0}, *args, ordered_list=True)
        self.assertEqual(query.params, (0,))
        self.assertIn("TOP 5", query.sql)
        self.assertIn("[i].[CreatedOn] DESC, [i].[IncidentId] DESC", query.sql)
        for cap in (0, 201, True, "5"):
            with self.assertRaises(InvalidQuery):
                compile_engine(sql, {"cap": cap, "state": 0}, *args)
        with self.assertRaises(InvalidQuery):
            compile_engine(sql + " -- comment", {"cap": 5, "state": 0}, *args, ordered_list=True)

    def test_two_parts_share_one_model_call_and_fail_independently(self):
        async def scenario():
            self.fake.response = {"queries": [
                dict(tables=["account"], sql=self.fake.sql, params={}, answer_kind="count", label="شرکت‌ها"),
                dict(tables=[], sql=None, params={}, answer_kind="count", label="فرصت‌ها"),
            ]}
            app = self.app()
            async with self.client(app) as client:
                await self.enter_owner(app, client)
                payload = {**ASK, "question": "چند شرکت داریم و چند فرصت باز داریم؟"}
                reply = (await client.post("/api/text2sql", json=payload)).json()
                self.assertEqual([part["code"] for part in reply["queries"]],
                                 ["done", "reference_scope_unavailable"])
                self.assertEqual((len(self.fake.calls), len(self.reader.sent)), (1, 1))
        asyncio.run(scenario())

    def test_owner_projection_requires_the_registered_columns(self):
        from app.text2sql.engine import Engine
        from app.text2sql.service import StopTurn

        draft, snapshot, owner = approved_catalog()
        allowed = bind_owner_installation(draft, snapshot, owner.sql_grant)
        self.assertIn("OwnerId", allowed.sources["incident"]["columns"])
        self.assertIn("OwnerIdName", allowed.sources["incident"]["columns"])
        sources = {key: dict(value) for key, value in snapshot.sources.items()}
        sources["incident"]["columns"] = tuple(name for name in sources["incident"]["columns"]
                                              if name not in {"OwnerId", "OwnerIdName"})
        denied = bind_owner_installation(draft, replace(snapshot, sources=sources), owner.sql_grant)
        engine = Engine(denied, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        with self.assertRaises(StopTurn) as error:
            engine._check_owner("هر مالک چند تیکت باز دارد؟")
        self.assertEqual(error.exception.code, "reference_scope_unavailable")

    def test_jalali_bounds_apply_only_to_owner_confirmed_incident_storage(self):
        from app.text2sql.engine import Engine, compile_engine, question_bounds
        from app.text2sql.service import StopTurn

        question = "در آبان ۱۴۰۵ چند تیکت ثبت شده؟"
        bounds = question_bounds(question)
        self.assertEqual(bounds, ("2026-10-22T20:30:00", "2026-11-21T20:30:00"))
        draft, snapshot, owner = approved_catalog()
        catalog = bind_owner_installation(draft, snapshot, owner.sql_grant)
        engine = Engine(catalog, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        self.assertEqual(engine._date_fields(question), (bounds, ("incident",)))
        self.assertEqual(catalog.sources["incident"]["columns"]["CreatedOn"]["timezone"], "UTC")
        self.assertNotEqual(catalog.sources["invoice"]["columns"]["CreatedOn"]["timezone"], "UTC")
        without_incident = replace(catalog, sources={key: spec for key, spec in catalog.sources.items() if key != "incident"})
        limited = Engine(without_incident, None, SimpleNamespace(live=True), None, None,
                         authorization_check=self.authorize)
        with self.assertRaises(StopTurn):
            limited._date_fields(question)
        self.assertEqual(engine._date_fields("این ماه")[1], ("incident",))
        sql = "SELECT COUNT_BIG(i.IncidentId) AS N FROM dbo.Incident i WHERE i.CreatedOn >= @period_start AND i.CreatedOn < @period_end"
        params = dict(zip(("period_start", "period_end"), bounds))
        query = compile_engine(sql, params, catalog, ["incident"], None, "query")
        engine._verify_intent(question, query, {"sources": ["incident"], "kind": "count", "bounds": bounds})
        with self.assertRaises(InvalidQuery):
            engine._verify_intent(question, query, {"sources": ["incident"], "kind": "count", "bounds": bounds[::-1]})

    def test_reserved_company_bind_is_restricted_to_the_resolved_id(self):
        from app.text2sql.engine import compile_engine
        draft, snapshot, owner = approved_catalog()
        catalog = bind_owner_installation(draft, snapshot, owner.sql_grant)
        ident = "00000000-0000-0000-0000-000000000001"
        args = (catalog, ["account"], ident, "query")
        query = compile_engine("SELECT a.Name FROM dbo.Account a WHERE a.AccountId = @account_id", {}, *args)
        self.assertEqual(query.params, (ident, ident))
        with self.assertRaises(InvalidQuery):
            compile_engine("SELECT a.Name FROM dbo.Account a WHERE a.Name = @account_id", {}, *args)
        with self.assertRaises(InvalidQuery):
            compile_engine("SELECT a.Name FROM dbo.Account a WHERE a.AccountId = @account_id",
                           {"account_id": ident}, *args)

    def test_ranking_uses_the_requested_limit_or_the_existing_ceiling(self):
        from app.text2sql.engine import ranking_limit
        from app.text2sql.validation import MAX_ROWS
        self.assertEqual(ranking_limit("۵ مشتری با بیشترین تیکت با اسم"), 5)
        self.assertEqual(ranking_limit("مشتری‌هایی که بیشترین تیکت را دارند"), MAX_ROWS)
        self.assertIsNone(ranking_limit("تیکت‌های باز را نشان بده"))

    def test_highest_invoice_with_customer_is_one_question(self):
        from app.text2sql.engine import Engine
        question = "بیشترین مبلغ فاکتور چقدر بوده و برای کدام مشتری است؟"
        self.assertEqual(Engine._question_parts(question), (question,))
        from app.text2sql.engine import SYSTEM_TASK
        self.assertIn("attributes of the same selected record", SYSTEM_TASK)
        self.assertIn("return one query", SYSTEM_TASK)
        self.assertIn("separate result sets", SYSTEM_TASK)

    def test_company_total_cannot_silently_filter_to_open_tickets(self):
        from app.text2sql.engine import Engine, compile_engine
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        engine = Engine(bound, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        ident = "00000000-0000-0000-0000-000000000001"
        args = (bound, ["incident"], ident, "query")
        plan = {"sources": ["incident"], "kind": "count", "scope": "named"}
        sql = "SELECT COUNT_BIG(i.IncidentId) AS N FROM dbo.Incident i"
        question = "شرکت نمونه چند تیکت زده؟"
        engine._verify_intent(question, compile_engine(sql, {}, *args), plan)
        with self.assertRaises(InvalidQuery):
            engine._verify_intent(question, compile_engine(sql + " WHERE i.StateCode = @state",
                                                           {"state": 0}, *args), plan)

    def test_stable_open_customer_group_compiles_only_typed_approved_columns(self):
        from app.text2sql.engine import Engine, compile_engine
        draft, snapshot, owner = approved_catalog()
        snapshot = replace(snapshot, entity_codes={"account": 1, "contact": 2})
        installation = bind_owner_installation(draft, snapshot, owner.sql_grant)
        installation.sources["incident"]["codes"]["StateCode"] = {"0": "باز"}
        engine = Engine(installation, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        q = "تیکت های باز هر مشتری با اسم"
        plan = engine._open_customer_plan(q, ("incident",))
        query = compile_engine(plan["sql"], plan["params"], installation, plan["sources"], None, "query")
        self.assertEqual(query.params, (1, 2, 0))
        self.assertIn("COUNT_BIG(*)", query.sql)
        self.assertNotIn("TicketNumber", query.sql)
        self.assertNotIn("StatusCode", query.sql)
        engine._verify_intent(q, query, plan)
        self.assertIsNone(engine._open_customer_plan(q + " با اولویت بالا", ("incident",)))

    def test_count_group_has_stable_descending_count_and_ascending_keys(self):
        from app.text2sql.engine import compile_engine
        draft, snapshot, owner = approved_catalog()
        installation = bind_owner_installation(draft, snapshot, owner.sql_grant)
        source = ("SELECT i.CustomerId, i.CustomerIdType, COUNT_BIG(*) AS N FROM dbo.Incident i "
                  "WHERE i.StateCode = @state GROUP BY i.CustomerId, i.CustomerIdType")
        args = ({"state": 0}, installation, ["incident"], None, "query")
        for suffix in ("", " ORDER BY N DESC"):
            with self.subTest(suffix=suffix):
                query = compile_engine(source + suffix, *args)
                self.assertIn("ORDER BY COUNT_BIG(*) DESC, i.CustomerId ASC, i.CustomerIdType ASC", query.sql)
                self.assertEqual(query.params, (0,))
        explicit = compile_engine(source + " ORDER BY N DESC, i.CustomerId ASC, i.CustomerIdType ASC", *args)
        self.assertIn("ORDER BY N DESC, i.CustomerId ASC, i.CustomerIdType ASC", explicit.sql)

    def test_typed_company_total_preserves_guard_and_gemini_zero_temperature(self):
        from app.providers.gemini import GeminiProvider
        from app.text2sql.engine import Engine, compile_engine
        draft, snapshot, owner = approved_catalog()
        installation = bind_owner_installation(draft, snapshot, owner.sql_grant)
        engine = Engine(installation, None, SimpleNamespace(live=True), None, None, authorization_check=self.authorize)
        question = "شرکت نمونه چند تیکت زده؟"
        plan = engine._company_total_plan(question, ("incident",))
        self.assertEqual(plan["company_name"], "نمونه")
        ident = "00000000-0000-0000-0000-000000000001"
        query = compile_engine(plan["sql"], plan["params"], installation, plan["sources"], ident, "query")
        self.assertNotIn("StateCode", query.sql)
        engine._verify_intent(question, query, plan)
        self.assertIsNone(engine._company_total_plan("شرکت نمونه چند تیکت باز زده؟", ("incident",)))
        self.assertIsNone(engine._company_total_plan("شرکت نمونه از دیروز چند تیکت زده؟", ("incident",)))
        gemini = GeminiProvider(Settings(_env_file=None), model="gemini-fixture", api_key="offline-fixture")
        reply = {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]}
        with patch.object(gemini, "_request", return_value=reply) as send:
            gemini.generate("offline fixture", system="unit test", json_mode=True)
        self.assertEqual(send.call_args.kwargs["payload"]["generationConfig"]["temperature"], 0.0)

    def test_engine_context_is_bounded_by_the_executable_catalog(self):
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        context = bound.engine_context("فاکتورهای نمونه")
        self.assertEqual(set(context["index"]), set(bound.sources))
        self.assertEqual(len(context["columns"]), 4)
        self.assertIn("InvoiceNumber", context["columns"]["invoice"])
        self.assertNotIn("Description", str(context))
        self.assertNotIn("Annotation", str(context))
        for key, columns in context["columns"].items():
            for name in bound.sources[key]["columns"]:
                self.assertIn(name + " [", columns)

    def test_installation_intersection_keeps_only_existing_grant_and_edges(self):
        draft, snapshot, owner = approved_catalog()
        bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
        self.assertEqual(set(bound.sources), {"account", "contact", "incident", "opportunity", "invoice", "lead"})
        self.assertEqual(bound.name, owner.sql_grant.catalog_version)
        self.assertNotIn("Description", bound.sources["account"]["columns"])
        self.assertNotIn("StateCode", bound.sources["opportunity"]["columns"])
        self.assertFalse(bound.company_phones_enabled)
        self.assertTrue(bound.sources["incident"]["company"])
        narrowed = replace(snapshot, relationships=tuple(e for e in snapshot.relationships if e["from"] != "incident"))
        bound = bind_owner_installation(draft, narrowed, owner.sql_grant)
        self.assertNotIn("company", bound.sources["incident"])
        fixture = load_installation(CATALOG.with_name("fixture.json"), environment="fixture")
        with self.assertRaises(ValueError):
            bind_owner_installation(fixture, snapshot, owner.sql_grant)

    def test_masked_account_description_is_display_only(self):
        async def scenario():
            draft, snapshot, owner = approved_catalog(description=True)
            bound = bind_owner_installation(draft, snapshot, owner.sql_grant)
            for sql, params in [
                ("SELECT COUNT(a.Description) AS N FROM dbo.Account a", {}),
                ("SELECT a.Description AS Note FROM dbo.Account a ORDER BY Note", {}),
                ("SELECT a.Description FROM dbo.Account a WHERE a.Description = :p1", {"p1": "value"}),
                ("WITH c AS (SELECT a.Description AS Note FROM dbo.Account a) SELECT c.Note FROM c", {}),
                ("SELECT DISTINCT a.Description FROM dbo.Account a", {}),
            ]:
                with self.subTest(sql=sql), self.assertRaises(InvalidQuery):
                    compile_query(sql, params, bound, ["account"])
            self.fake.sql = "SELECT a.Description AS Note FROM dbo.Account a"
            app = self.app(description=True)
            async with self.client(app) as client:
                await self.enter_owner(app, client)
                result = (await client.post("/api/text2sql", json=ASK)).json()
                self.assertEqual(result["code"], "done", result)
                masked = result["table"]["rows"][0][0]
                self.assertIn("متن مجاز", masked)
                self.assertNotIn("ExampleTestSecret", masked)
                self.assertNotIn("ExampleTestSecret", str(self.fake.calls))
                log = (self.budget_folder / "turns.jsonl").read_text(encoding="utf-8")
                self.assertNotIn("ExampleTestSecret", log)

        asyncio.run(scenario())

    def test_wire_ledger_cannot_recreate_an_issued_file(self):
        ledger = open_wire_ledger(self.budget_folder)
        ledger.reserve("sql", "test", "r")
        self.assertEqual(open_wire_ledger(self.budget_folder).usage()["sql"], 1)
        ledger.path.unlink()
        with self.assertRaisesRegex(BudgetError, "budget_unavailable"):
            open_wire_ledger(self.budget_folder)


if __name__ == "__main__":
    unittest.main()
