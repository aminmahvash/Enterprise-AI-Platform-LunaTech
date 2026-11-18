"""Exercise live-version routing with synthetic metadata, without activating real versions."""
import json
from copy import deepcopy
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from app.sql_agent.catalog import ActiveSourcesSnapshot
from app.text2sql.catalog import Installation, bind_owner_installation
from app.text2sql.reader import Result
from app.text2sql.schema_manager import Activate, SchemaManager
from app.text2sql.schema_metadata import SchemaError
from app.text2sql.service import StopTurn
from app.text2sql.understood_engine import UnderstoodEngine
from app.text2sql.understanding import DataRequest, EXAMPLES


KEY = "scope_fixture_event"
COLUMNS = {"EntryId": {"type": "uniqueidentifier"}, "CreatedOn": {"type": "datetime"}}


def base_catalog(environment="fixture"):
    def source(table, parent=False):
        return dict(schema="dbo", table=table, key="EntryId", meaning="رویداد", columns={
            name: {**info, "meaning": name} for name, info in COLUMNS.items()}, parent_required=parent)
    return Installation("fixture", "fixture", environment,
                        {"seed": source("Seed"), "old_events": source("ServiceEventBase", True)}, (), {})


class CatalogModel:
    """A typed provider fixture using only the catalog supplied by the turn."""
    def __init__(self):
        self.inputs = []

    def generate(self, payload, stage, rid):
        self.inputs.append((stage, payload))
        if stage == "understand":
            key = next((key for key, item in payload["catalog"].items()
                        if item["table"] == "ServiceEvent"), None)
            value = dict(kind="data" if key else "unsupported_concept", corrected="چند رویداد داریم؟",
                         requests=[], action="none", ordinal=None, choice_role="unknown",
                         keep_filters=False, answer="")
            if key:
                value["primary_source"] = key
                value["requests"] = [dict(question="چند رویداد داریم؟", source=key, operation="count",
                    intent="free_sql", names=[], state="", period="", date_field="created", limit=None,
                    order="default", metric="count", group="none")]
            else:
                value["unsupported_concept"] = dict(concept="رویدادها", nearest_source=None)
        else:
            assert stage == "understood_sql"
            value = dict(sql="SELECT COUNT_BIG(*) AS TotalCount FROM dbo.ServiceEvent", binds=[], answer_kind="count")
        return SimpleNamespace(content=json.dumps(value), usage={}, model="fixture", provider="local")


class ActiveSchemaRoutingTest(TestCase):
    def test_batch_activation_checks_every_draft_before_one_atomic_version(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            engine, principal, _, _ = self.prepare(folder)
            manager = engine.schema_manager
            principal.pair_key = lambda: 'fixture'
            self.pointer(folder, 1)
            first = manager.document(1)['overlays']['[dbo].[ServiceEvent]']
            second = deepcopy(first)
            second['structure']['table'] = 'SecondEvent'
            manager.snapshot.sources['scope_second'] = dict(schema='dbo', physical_name='SecondEvent',
                                                           columns=list(COLUMNS), id_column='EntryId')
            manager.metadata.verify_projection = Mock()
            manager.metadata.draft = lambda schema, table, names, rid: (first if table == 'ServiceEvent' else second)['structure']
            manager.verify_base_projection = Mock()
            bodies = []
            for review in (first, second):
                token = str(uuid4())
                manager.drafts[token] = ('fixture', dict(base_version=1, structure=review['structure']))
                bodies.append(Activate(draft_id=token, base_version=1, proposal=review['proposal']))
            invalid = bodies[1].model_copy(update={'proposal': {'columns': {'Invented': 'bad'}}})
            with self.assertRaises(SchemaError):
                manager.activate_batch(principal, [bodies[0], invalid], 'fixture')
            self.assertEqual(manager.version(), 1)
            self.assertFalse((folder / 'schema_v2.json').exists())
            result = manager.activate_batch(principal, bodies, 'fixture', 'fixture audit')
            self.assertEqual(result['active'], 2)
            self.assertEqual(len(manager.document(2)['overlays']), 2)
            self.assertEqual(manager.document(2)['change']['audit_note'], 'fixture audit')
            self.assertFalse(manager.drafts)

    def prepare(self, folder):
        base = base_catalog()
        overlay = {"[dbo].[ServiceEvent]": dict(
            structure=dict(schema="dbo", table="ServiceEvent", columns=COLUMNS,
                           keys=dict(primary_column="EntryId")),
            proposal=dict(table_title="رویدادهای کاربران", columns={"EntryId": "شناسه", "CreatedOn": "تاریخ"},
                          guidance="Use the creator of the event, never its assignee.",
                          synonyms=["رویداد"], default_columns=["EntryId", "CreatedOn"], states=[], questions=[]))}
        for version, overlays in ((0, {}), (1, overlay)):
            (folder / f"schema_v{version}.json").write_text(json.dumps(dict(version=version, overlays=overlays)), encoding="utf-8")
        self.pointer(folder, 0)
        snapshot = SimpleNamespace(sources={KEY: dict(schema="dbo", physical_name="ServiceEvent",
            id_column="", columns=list(COLUMNS))})
        manager = SchemaManager(folder, Mock(), None, installation=base, snapshot=snapshot)
        model = CatalogModel()
        reader = Mock(live=False)
        reader.execute.return_value = Result(["TotalCount"], [[7]])
        engine = UnderstoodEngine(base, model, reader, Mock(), folder / "turns.jsonl",
                                  authorization_check=lambda principal: True)
        engine.schema_manager = manager
        principal = SimpleNamespace(organization_id="fixture", user_id="fixture", auth_source="synthetic_identity")
        return engine, principal, model, reader

    @staticmethod
    def pointer(folder, version):
        (folder / "schema_active.json").write_text(json.dumps(dict(active=version)), encoding="utf-8")

    def test_new_active_source_routes_immediately_and_inactive_source_stays_unsupported(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            engine, principal, model, reader = self.prepare(folder)
            before = engine.turn(principal, "چند رویداد داریم؟", None, None)
            self.assertEqual(before["code"], "unsupported_concept")
            reader.execute.assert_not_called()
            self.pointer(folder, 1)  # Simulate the atomic pointer publish on fixture files only.
            active = engine.turn(principal, "چند رویداد داریم؟", None, None)
            self.assertEqual(active["code"], "done")
            self.assertIn("ServiceEvent", reader.execute.call_args.args[0].sql)
            self.assertEqual(reader.execute.call_count, 1)
            catalog = next(value["catalog"] for stage, value in reversed(model.inputs) if stage == "understand")
            self.assertIn(KEY, catalog)
            self.assertNotIn("old_events", catalog)
            self.assertEqual(catalog[KEY]["meaning"], "رویدادهای کاربران")
            self.assertEqual(catalog[KEY]["synonyms"], ["رویداد"])
            for stage in ("understand", "understood_sql"):
                prompt = next(payload for name, payload in reversed(model.inputs) if name == stage)
                self.assertIn("creator", prompt["owner_reviewed_schema_hints"][KEY]["guidance"])
            self.pointer(folder, 0)
            after = engine.turn(principal, "چند رویداد داریم؟", None, None)
            self.assertEqual(after["code"], "unsupported_concept")
            self.assertEqual(reader.execute.call_count, 1)

    def test_hints_use_the_same_projection_even_if_pointer_changes_mid_turn(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            engine, _, _, _ = self.prepare(folder)
            self.pointer(folder, 1)
            selected = engine.schema_manager.installation_for(engine.installation, "fixture")
            self.pointer(folder, 0)
            self.assertEqual(engine.schema_manager.hints(selected)[KEY]["synonyms"], ["رویداد"])
            self.assertEqual(engine.schema_manager.hints(engine.installation), {})

    def test_parent_scope_is_a_permission_fact_and_cannot_be_bypassed_by_a_model_key(self):
        base = base_catalog("live")
        approved = {key: dict(schema=spec["schema"], physical_name=spec["table"], columns=list(COLUMNS),
                             parent_required=spec["parent_required"]) for key, spec in base.sources.items()}
        snapshot = ActiveSourcesSnapshot(approved, (), "fixture")
        with patch("app.text2sql.catalog.require_pilot_data_access"):
            bound = bind_owner_installation(base, snapshot, None)
        self.assertTrue(bound.sources["old_events"]["parent_required"])
        engine = object.__new__(UnderstoodEngine)
        engine.installation = bound
        request = DataRequest(question="چند رویداد داریم؟", source="old_events", operation="count",
            intent="free_sql", names=[], state="", period="", date_field="created", limit=None,
            order="default", metric="count", group="none")
        with self.assertRaisesRegex(StopTurn, "reference_scope_unavailable"):
            engine._data(None, None, None, request, request.question, None, {}, None, chosen=None)

    def test_examples_do_not_unconditionally_label_a_concept_as_unavailable(self):
        self.assertFalse(any(example.get("kind") == "unsupported_concept" for example in EXAMPLES))

    def test_guidance_is_bounded_and_trace_contains_only_fingerprint_and_size(self):
        engine = object.__new__(UnderstoodEngine)
        engine.installation = base_catalog()
        engine.schema_manager = Mock()
        engine.schema_manager.hints.return_value = {"seed": {"guidance": "private policy " * 1000}}
        trace = {"request_id": "fixture"}
        with patch("app.sql_agent.trace.event") as event:
            hints = engine._schema_hints(trace, "understand")
        self.assertEqual(len(hints["seed"]["guidance"]), 3000)
        self.assertTrue(trace["schema_guidance"][0]["guidance_truncated"])
        self.assertNotIn("private policy", json.dumps(trace))
        self.assertEqual(event.call_args.kwargs["guidance_chars"], 3000)
