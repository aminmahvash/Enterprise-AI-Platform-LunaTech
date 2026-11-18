"""Reproduce proposal limits and missing view keys without publishing any schema."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from unittest.mock import patch

from app.text2sql.catalog import load_installation
from app.text2sql.metadata import KEYS
from app.text2sql.schema_manager import BuildDraft, SchemaManager, validate_proposal
from app.text2sql.schema_metadata import SchemaError, SchemaMetadata, qualified
from app.text2sql.schema_projection import _source, compile_installation


FORMS = {
    "ActivityPointer": {
        "key": "ActivityId", "title": "فعالیت‌ها",
        "columns": {"ActivityId": "شناسه فعالیت", "Subject": "موضوع", "CreatedOn": "تاریخ ایجاد"},
        "synonyms": ["فعالیت"], "questions": ["چند فعالیت داریم؟", "فعالیت‌ها را لیست کن", "چند فعالیت این ماه ایجاد شده؟"],
    },
    "new_CaseTimers": {
        "key": "new_CaseTimersId", "title": "زمان‌سنج پرونده‌ها",
        "columns": {"new_CaseTimersId": "شناسه زمان‌سنج", "new_name": "نام", "CreatedOn": "تاریخ ایجاد"},
        "synonyms": ["زمان‌سنج پرونده"], "questions": ["چند زمان‌سنج داریم؟", "زمان‌سنج‌ها را لیست کن", "چند زمان‌سنج این ماه ایجاد شده؟"],
    },
    "new_asterisklog": {
        "key": "new_asterisklogId", "title": "گزارش تماس‌ها",
        "columns": {"new_asterisklogId": "شناسه تماس", "new_CallDateTime": "زمان تماس", "new_TalkTime": "مدت مکالمه"},
        "synonyms": ["گزارش تماس"], "questions": ["چند تماس داریم؟", "تماس‌ها را لیست کن", "مدت مکالمه‌ها چقدر است؟"],
    },
}


class MetadataFixture(SchemaMetadata):
    def __init__(self, crm_key=None):
        super().__init__(None)
        self.crm_key = crm_key
        self.base_reads = []

    def object(self, schema, table, rid):
        form = FORMS[table]
        rows = []
        for name in form["columns"]:
            kind = "nvarchar"
            if name == form["key"]:
                kind = "uniqueidentifier"
            elif name in ("CreatedOn", "new_CallDateTime"):
                kind = "datetime"
            elif name == "new_TalkTime":
                kind = "int"
            rows.append(dict(name=name, DataType=kind, max_length=100, precision=0, scale=0, is_nullable=False))
        return rows

    def attributes(self, *args):
        return None

    def optional(self, *args):
        return [{"PrimaryIdAttribute": self.crm_key}] if self.crm_key else None

    def attribute_labels(self, *args):
        return {}

    def rows(self, statement, params, rid, limit=2048):
        if statement == KEYS and params[1].endswith("Base"):
            self.base_reads.append(params[1])
            if params[1] == "ActivityPointerBase":
                return [dict(name="ActivityId", is_primary_key=True)]
        return []

    def relationships(self, *args):
        return None

    def option_labels(self, *args):
        return None


class DraftFixTest(TestCase):
    def test_409_response_and_trace_preserve_the_safe_rejection_fields(self):
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from app.core.auth import get_authorized_principal
        from app.text2sql.schema_routes import install
        app = FastAPI()
        principal = SimpleNamespace()
        app.dependency_overrides[get_authorized_principal] = lambda: principal
        @app.middleware("http")
        async def authenticate(request: Request, call_next):
            request.state.authenticated_principal = principal
            return await call_next(request)
        manager = Mock()
        manager.build.side_effect = lambda *args: validate_proposal({"questions": ["private input"] * 4}, {"columns": {}})
        install(app, manager, principal, lambda current: True)
        with patch('app.text2sql.schema_routes.event') as event, TestClient(app) as client:
            response = client.post('/api/schema/build-draft', json=dict(
                source=dict(schema_name="dbo", table="Example", columns=["RecordId"]),
                provider="local", model="fixture", use_model=False))
        self.assertEqual(response.status_code, 409)
        detail = response.json()["detail"]
        self.assertEqual(detail["field"], "questions")
        self.assertEqual(detail["reason_code"], "proposal_too_long")
        self.assertNotIn("private input", response.text)
        self.assertEqual(event.call_args.kwargs["field"], "questions")

    def test_owner_trace_retains_rejection_metadata_and_omits_model_text(self):
        from app.sql_agent.owner_diagnostics import TraceSink
        with TemporaryDirectory() as folder:
            sink = TraceSink(folder, 'fixture-key', SimpleNamespace(sources={}), 'fixture-build')
            sink.emit('fixture', 'schema_operation_rejected', dict(stage='activate', reason_code='key_not_selected',
                field='ActivityId', conflicting_table='ActivityPointerBase', message='private model text'))
            record = json.loads(Path(folder, 'owner-trace.jsonl').read_text(encoding='utf-8'))
            self.assertEqual(record['field'], 'ActivityId')
            self.assertEqual(record['reason_code'], 'key_not_selected')
            self.assertEqual(record['conflicting_table'], 'ActivityPointerBase')
            self.assertNotIn('private model text', json.dumps(record))

    def test_original_generic_error_is_a_length_error_not_a_synonym_collision(self):
        structure = {"columns": {}, "option_labels": None}
        # The old validator accepted these aliases too. Keep its semantics.
        doc, _ = validate_proposal({"synonyms": ["فعالیت", "تیکت جواب‌داده", "حل پرونده"]}, structure)
        self.assertEqual(len(doc["synonyms"]), 3)
        for field, count in (("questions", 4), ("synonyms", 21), ("default_columns", 31)):
            with self.assertRaises(SchemaError) as caught:
                validate_proposal({field: ["نمونه"] * count}, structure)
            self.assertEqual(caught.exception.reason_code, "proposal_too_long")
            self.assertEqual(caught.exception.field, field)

    def test_invalid_column_label_identifies_the_column_without_echoing_input(self):
        with self.assertRaises(SchemaError) as caught:
            validate_proposal({"columns": {"ActivityId": ["UNTRUSTED_MODEL_TEXT"]}}, {"columns": {"ActivityId": {}}})
        self.assertEqual(caught.exception.field, "ActivityId")
        self.assertNotIn("UNTRUSTED", str(caught.exception))

    def test_crm_primary_id_has_priority_over_base_and_convention(self):
        metadata = MetadataFixture(crm_key="Subject")
        columns, _ = metadata.columns("dbo", "ActivityPointer", "fixture")
        self.assertTrue(columns["Subject"]["primary"])
        self.assertEqual(metadata.base_reads, [])

    def test_three_drafts_compile_with_empty_registered_key_without_activation(self):
        base = load_installation(Path(__file__).parent / "app/text2sql/installations/lunatech-review.json", environment="live")
        for table, form in FORMS.items():
            with self.subTest(table=table), TemporaryDirectory() as directory:
                folder = Path(directory)
                document = {"version": 14, "overlays": {}}
                (folder / "schema_v0.json").write_text(json.dumps({**document, "version": 0}), encoding="utf-8")
                (folder / "schema_v14.json").write_text(json.dumps(document), encoding="utf-8")
                (folder / "schema_active.json").write_text('{"active":14}', encoding="utf-8")
                original = {p.name: p.read_bytes() for p in folder.iterdir()}
                grant = dict(schema="dbo", physical_name=table, id_column="", columns=list(form["columns"]))
                snapshot = SimpleNamespace(sources={"fixture": grant})
                manager = SchemaManager(folder, MetadataFixture(), Mock(), installation=base, snapshot=snapshot)
                body = BuildDraft(source=dict(schema_name="dbo", table=table, columns=list(form["columns"])),
                                  provider="gemini", model="fixture", use_model=False)
                draft = manager.build(SimpleNamespace(pair_key=lambda: "fixture"), body, "fixture")
                structure = draft["structure"]
                self.assertEqual(structure["keys"]["primary_column"], form["key"])
                self.assertEqual(structure["keys"]["primary_source"],
                                 "Base primary key" if table == "ActivityPointer" else "TableId convention")
                proposal, rejected = validate_proposal(dict(table_title=form["title"], columns=form["columns"],
                    synonyms=form["synonyms"], questions=form["questions"], default_columns=list(form["columns"])), structure)
                self.assertEqual(rejected, [])
                compiled = compile_installation(base, snapshot, {qualified("dbo", table): dict(structure=structure, proposal=proposal)})
                self.assertEqual(compiled.sources["fixture"]["key"], form["key"])
                self.assertEqual(original, {p.name: p.read_bytes() for p in folder.iterdir()})
                manager.model.followup.assert_not_called()

    def test_missing_selected_key_keeps_its_name_and_reason_through_wrapping(self):
        structure = {"schema": "dbo", "table": "Example", "columns": {"Title": {"type": "nvarchar"}},
                     "keys": {"primary_column": "RecordId"}}
        with self.assertRaises(SchemaError) as caught:
            _source("fixture", {}, {"columns": ["Title", "RecordId"], "id_column": ""}, structure, {})
        error = caught.exception.at_source("[dbo].[Example]")
        self.assertEqual(error.field, "RecordId")
        self.assertEqual(error.reason_code, "key_not_selected")

    def test_metadata_cannot_replace_the_reviewed_baseline_key(self):
        structure = {"schema": "dbo", "table": "Example", "columns": {"OtherId": {"type": "uniqueidentifier"}},
                     "keys": {"primary_column": "OtherId"}}
        baseline = {"table": "Example", "key": "RecordId", "columns": {"RecordId": {"type": "uniqueidentifier"}}}
        with self.assertRaises(SchemaError) as caught:
            _source("fixture", baseline, {"columns": ["RecordId", "OtherId"], "id_column": "RecordId"}, structure, {})
        self.assertEqual(caught.exception.reason_code, "key_conflict")
        self.assertEqual(caught.exception.conflicting_table, "Example")
