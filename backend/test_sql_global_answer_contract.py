"""Standalone synthetic contract tests. PREPARED ONLY; execution needs owner approval.

Future command: python -B backend/test_sql_global_answer_contract.py
No pytest collection, golden builder, app.main, lifespan, or real pipeline is used.
Only the configuration I/O boundary is replaced inside app: Settings/get_settings.
The SELECT validator, masking and SQL service logic remain real.
Auth, SessionStore and router logic are not replaced and are outside dynamic coverage. ChatService/context/SSE/API and full HYBRID
dispatch are NOT dynamically covered: their imports require a real pipeline module.
Import/guard compatibility and native-library I/O remain unverified until execution.
"""
from __future__ import annotations

import sys

if not sys.dont_write_bytecode:
    raise RuntimeError("Run this standalone file with -B; no collection or implicit bytecode writes")

import builtins
import copy
import importlib
import importlib.abc
import importlib.util
import io
import json
import logging
import os
import socket
import subprocess
import types
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch


BACKEND = Path(__file__).resolve().parent
GLOBAL_QUESTION = "چند Case در کل دیتابیس داریم؟"
MODEL_ANSWER = "پاسخ مدل مصنوعی."
FORBIDDEN_ACCESS_ATTEMPTS: list[dict[str, str]] = []
COUNTERS = {
    "sql_generation": 0,
    "final_answer": 0,
    "fake_sql_execution": 0,
    "fake_sql_retry": 0,
    "fake_catalog_read": 0,
}

# Fill only after explicit approval of a disposable VM and its immutable roots.
# Required keys: reference, runtime_roots, dependency_roots, timezone_files.
# No current path, sys.prefix, environment variable or settings file is approval.
APPROVED_VM_RUNTIME = None


class ForbiddenIO(RuntimeError):
    pass


def deny(kind: str, method: str, *, attempts=None):
    log = FORBIDDEN_ACCESS_ATTEMPTS if attempts is None else attempts
    def blocked(*args, **kwargs):
        # Never record arguments: they might contain a credential or an address.
        log.append({"type": kind, "method": method})
        raise ForbiddenIO(f"Forbidden offline I/O: {kind}/{method}")
    return blocked


def synthetic_settings():
    return types.SimpleNamespace(
        sql_database="SYNTHETIC_DB", sql_default_database="SYNTHETIC_DB",
        sql_global_table_list=["PilotFacts"], sql_max_rows=200,
        sql_query_timeout=7, sql_analytics_max_tokens=128,
        sql_enabled=True, sql_host="synthetic.invalid",
        default_max_tokens=128, complex_task_max_tokens=256,
        provider_max_inflight=1, provider_max_waiters=0,
        provider_acquire_timeout_seconds=0.0,
        rag_sql_top_k=3, rag_sql_relevance_threshold=1.0,
        pilot_mode=True, pilot_dev_stub_auth=False, debug=False,
        environment="development", pilot_allow_files=False,
        pilot_allowlist_json=json.dumps({
            "fixture-user:fixture-org": "9999-12-31T23:59:59Z",
        }),
    )


class FileReadPolicy:
    """Lexical allowlist, NOT proof of actual symlink/junction boundaries.

    The VM operator must verify physical roots/reparse points and mount them
    read-only. This object never reads an approval file or runtime resources.
    """
    METADATA_NAMES = {"metadata", "wheel", "record", "entry_points.txt", "top_level.txt"}

    def __init__(self, backend, approval):
        self.backend = self.normalize(backend)
        self.code_root = self.normalize(os.path.join(self.backend, "app"))
        self.test_file = self.normalize(os.path.join(self.backend, "test_sql_global_answer_contract.py"))
        if not isinstance(approval, dict) or not isinstance(approval.get("reference"), str) or not approval["reference"].strip():
            raise RuntimeError("Explicit VM runtime/dependency approval is missing")
        self.runtime_roots = self.approved_paths(approval.get("runtime_roots"), "runtime_roots")
        self.dependency_roots = self.approved_paths(approval.get("dependency_roots"), "dependency_roots")
        for root in self.runtime_roots + self.dependency_roots:
            if self.within(root, self.backend) or self.within(self.backend, root):
                raise RuntimeError("Approved runtime/dependency roots must not overlap backend")
        self.timezone_files = self.approved_paths(approval.get("timezone_files"), "timezone_files")
        for resource in self.timezone_files:
            if not any(self.within(resource, root) for root in self.dependency_roots):
                raise RuntimeError("Timezone resource must belong to an approved dependency root")
            if "/tzdata/zoneinfo/" not in resource.replace("\\", "/").lower():
                raise RuntimeError("Only explicit tzdata timezone resources may be approved")

    @staticmethod
    def normalize(path):
        return os.path.normcase(os.path.abspath(os.fsdecode(path)))

    @staticmethod
    def within(path, root):
        return path == root or path.startswith(root.rstrip(os.sep) + os.sep)

    def approved_paths(self, paths, field):
        if not isinstance(paths, (list, tuple)) or not paths:
            raise RuntimeError("Explicit VM path list is missing: " + field)
        result = []
        for path in paths:
            if not isinstance(path, str) or not os.path.isabs(path) or path.startswith(("\\\\", "//")):
                raise RuntimeError("Approved paths must be explicit local absolute paths: " + field)
            if os.name == "nt" and not os.path.splitdrive(path)[0]:
                raise RuntimeError("Approved Windows paths must name an explicit drive: " + field)
            normalized = self.normalize(path)
            if not os.path.splitdrive(normalized)[1].strip("\\/"):
                raise RuntimeError("A whole filesystem/drive root cannot be approved")
            result.append(normalized)
        return tuple(result)

    def allows(self, filename):
        if not isinstance(filename, (str, bytes, os.PathLike)):
            return False
        path = self.normalize(filename)
        normalized = path.replace("\\", "/").lower()
        basename = os.path.basename(path).lower()
        if (basename.startswith(".env") or "golden_dataset" in basename
                or any(part in normalized for part in ("/data/", "/artifacts/", "/.git/", "/logs/"))
                or any(word in basename for word in ("credential", "secret", "private_key", "connection_string"))
                or normalized.endswith("/app/core/config.py") or "/core/__pycache__/config." in normalized):
            return False
        suffix = Path(path).suffix.lower()
        if path == self.test_file:
            return True
        if self.within(path, self.code_root):
            return suffix == ".py"  # No general backend data, archives or cached application code.
        runtime = any(self.within(path, root) for root in self.runtime_roots)
        dependency = any(self.within(path, root) for root in self.dependency_roots)
        if not (runtime or dependency):
            return False
        if suffix in {".py", ".pyc", ".pyd", ".dll", ".so"}:
            return True
        if dependency and os.path.basename(os.path.dirname(path)).lower().endswith(".dist-info"):
            return basename in self.METADATA_NAMES
        return dependency and path in self.timezone_files


class CleanupContractError(AssertionError):
    def __init__(self, issues, forbidden_count):
        self.issues = tuple(dict(issue) for issue in issues)
        self.forbidden_count = forbidden_count
        # Original unittest failures remain in TestResult; no raw exception args here.
        super().__init__("Offline cleanup failed: " + json.dumps({
            "issues": self.issues, "forbidden_count": forbidden_count,
        }, sort_keys=True))


class OfflineScope:
    """Reversible Python I/O guards; no claim about all native-library syscalls.

    Source/code and installed-library metadata/timezone resources may be read.
    Application data/config reads and every write are denied. The exact catalog
    file boundary, if used, returns an in-memory NEW synthetic catalog, never its
    on-disk contents. No existing project settings module is imported.
    """
    def __init__(self, vm_approval=None, *, forbidden_attempts=None, reporter=None):
        self.vm_approval = vm_approval
        self.file_policy = None
        self.guard_restorations = []
        self.state_restorations = []
        self.module_restorations = []
        self.cleanup_attempted = False
        self.restoration_succeeded = False
        self.cleanup_errors = []
        self.cleanup_exceptions = []  # Kept in memory; never printed with arguments.
        self.forbidden_attempts = FORBIDDEN_ACCESS_ATTEMPTS if forbidden_attempts is None else forbidden_attempts
        self.reporter = print if reporter is None else reporter
        self.library_status = {}
        self.module_map = sys.modules
        self.modules_before = set(sys.modules)
        self.path_before = list(sys.path)
        self.meta_path_before = list(sys.meta_path)
        self.bytecode_before = sys.dont_write_bytecode
        self.handlers_before = list(logging.getLogger().handlers)
        self.logging_level_before = logging.getLogger().level
        self.settings = synthetic_settings()
        self.active = False
        self.catalog_path = os.path.normcase(str(BACKEND / "app" / "schema_catalog.json"))

    @staticmethod
    def restoration(name, callback, verify=None):
        return {"name": name, "callback": callback, "verify": verify,
                "attempted": False, "succeeded": False}

    def replace(self, obj, name, value):
        if not hasattr(obj, name):
            raise RuntimeError(f"Required guard hook missing: {name}")
        own_attribute = name in vars(obj)
        original = vars(obj).get(name)
        def restore():
            if own_attribute:
                setattr(obj, name, original)
            elif name in vars(obj):
                delattr(obj, name)
        def restored():
            return (name in vars(obj) and vars(obj)[name] is original) if own_attribute else name not in vars(obj)
        # Journal BEFORE mutation: even a setter that changes state then raises is covered.
        self.guard_restorations.append(self.restoration(name, restore, restored))
        setattr(obj, name, value)
        if getattr(obj, name) is not value:
            raise RuntimeError(f"Guard installation failed: {name}")

    def replace_module(self, name, module):
        present = name in self.module_map
        original = self.module_map.get(name)
        def restore():
            if present:
                self.module_map[name] = original
            else:
                self.module_map.pop(name, None)
        def restored():
            return self.module_map.get(name) is original if present else name not in self.module_map
        self.guard_restorations.append(self.restoration("module:" + name, restore, restored))
        self.module_map[name] = module
        if self.module_map.get(name) is not module:
            raise RuntimeError("Module guard installation failed: " + name)

    def optional_module(self, name):
        # A missing top-level library is distinct from an import/hook failure.
        if importlib.util.find_spec(name) is None:
            self.library_status[name] = "absent"
            return None
        try:
            module = importlib.import_module(name)
        except Exception as exc:
            raise RuntimeError(f"Guard dependency import failed: {name}/{type(exc).__name__}") from None
        self.library_status[name] = "present; hooks required"
        return module

    def source_read_allowed(self, filename):
        if self.file_policy is None:
            raise RuntimeError("File policy was not configured with explicit VM approval")
        return self.file_policy.allows(filename)

    def guarded_open(self, original):
        def opened(file, mode="r", *args, **kwargs):
            writable = any(c in mode for c in "wax+")
            path = None
            if isinstance(file, (str, bytes, os.PathLike)):
                path = os.path.normcase(os.path.abspath(os.fsdecode(file)))
            if path == self.catalog_path and not writable:
                COUNTERS["fake_catalog_read"] += 1
                text = json.dumps({"tables": {"pilotfacts": {
                    "physical_name": "PilotFacts", "columns": ["value"],
                }}, "relationships": [], "object_type_codes": {}})
                return io.BytesIO(text.encode("utf-8")) if "b" in mode else io.StringIO(text)
            if writable or not self.source_read_allowed(file):
                return deny("file_write" if writable else "application_file_read", "open",
                            attempts=self.forbidden_attempts)()
            return original(file, mode, *args, **kwargs)
        return opened

    def install(self):
        self.file_policy = FileReadPolicy(BACKEND, self.vm_approval)
        if any(n == "app" or n.startswith("app.") for n in sys.modules):
            raise RuntimeError("Use a fresh standalone interpreter; app was already imported")
        self.active = True
        # State restorations are registered before ANY state mutation or import.
        self.state_restorations.extend([
            self.restoration("logging.level", lambda: logging.getLogger().setLevel(self.logging_level_before),
                             lambda: logging.getLogger().level == self.logging_level_before),
            self.restoration("logging.handlers", lambda: setattr(logging.getLogger(), "handlers", self.handlers_before),
                             lambda: logging.getLogger().handlers == self.handlers_before),
            self.restoration("sys.dont_write_bytecode", lambda: setattr(sys, "dont_write_bytecode", self.bytecode_before),
                             lambda: sys.dont_write_bytecode == self.bytecode_before),
            self.restoration("sys.meta_path", lambda: sys.meta_path.__setitem__(slice(None), self.meta_path_before),
                             lambda: sys.meta_path == self.meta_path_before),
            self.restoration("sys.path", lambda: sys.path.__setitem__(slice(None), self.path_before),
                             lambda: sys.path == self.path_before),
        ])
        sys.dont_write_bytecode = True
        self.replace(os, "environ", {})  # Python environment boundary; no credential values are read.
        sys.path.insert(0, str(BACKEND))
        known_loggers = [logging.getLogger()] + [l for l in logging.Logger.manager.loggerDict.values()
                                                   if isinstance(l, logging.Logger)]
        if any(isinstance(h, logging.FileHandler) for l in known_loggers for h in l.handlers):
            raise RuntimeError("Preloaded file logger: require a clean standalone interpreter")
        logging.getLogger().handlers = [logging.NullHandler()]
        class NoPipelineImports(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if any(fullname == p or fullname.startswith(p + ".") for p in
                       ("app.main", "app.core.container", "app.rag")):
                    return deny("prohibited_module_import", "pipeline/main/container")()
                return None
        sys.meta_path.insert(0, NoPipelineImports())

        for name in ("connect", "connect_ex", "send", "sendall", "sendto"):
            self.replace(socket.socket, name, deny("network", "socket." + name))
        for name in ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
            self.replace(socket, name, deny("network", "socket." + name))
        import _socket
        for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
            self.replace(_socket, name, deny("network", "_socket." + name))
        for name in ("Popen", "run", "check_output", "check_call", "call"):
            self.replace(subprocess, name, deny("process", "subprocess." + name))
        self.replace(os, "system", deny("process", "os.system"))
        self.replace(builtins, "open", self.guarded_open(builtins.open))
        self.replace(io, "open", self.guarded_open(io.open))
        import _io
        original_code_open = _io.open_code
        def code_open(path):
            if not self.source_read_allowed(path):
                return deny("application_file_read", "open_code")()
            return original_code_open(path)
        self.replace(_io, "open_code", code_open)
        original_os_open = os.open
        def os_open(path, flags, *args, **kwargs):
            write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            if flags & write_flags or not self.source_read_allowed(path):
                return deny("file_write" if flags & write_flags else "application_file_read", "os.open")()
            return original_os_open(path, flags, *args, **kwargs)
        self.replace(os, "open", os_open)
        for name in ("mkdir", "makedirs", "remove", "unlink", "rename", "replace", "rmdir"):
            self.replace(os, name, deny("file_write", "os." + name))
        self.replace(logging.FileHandler, "__init__", deny("file_write", "FileHandler"))

        # Configuration is the sole replaced app module: a settings I/O boundary.
        config = types.ModuleType("app.core.config")
        config.Settings = types.SimpleNamespace
        config.get_settings = lambda: self.settings
        self.replace_module("app.core.config", config)

        dotenv = self.optional_module("dotenv")
        if dotenv is not None:
            for name in ("load_dotenv", "dotenv_values", "find_dotenv"):
                self.replace(dotenv, name, deny("dotenv", "dotenv." + name))
            main = importlib.import_module("dotenv.main")
            for name in ("load_dotenv", "dotenv_values", "find_dotenv"):
                self.replace(main, name, deny("dotenv", "dotenv.main." + name))
        settings_library = self.optional_module("pydantic_settings")
        if settings_library is not None:
            sources = importlib.import_module("pydantic_settings.sources")
            self.replace(sources.DotEnvSettingsSource, "_load_env_vars", deny("dotenv", "DotEnvSettingsSource"))

        odbc = self.optional_module("pyodbc")
        if odbc is None:
            # A narrow missing-ODBC boundary with NO route to a real client.
            odbc = types.ModuleType("pyodbc")
            odbc.Error = RuntimeError
            odbc.connect = deny("odbc", "pyodbc.connect")
            odbc.drivers = deny("odbc", "pyodbc.drivers")
            self.replace_module("pyodbc", odbc)
        else:
            for name in ("connect", "drivers"):
                self.replace(odbc, name, deny("odbc", "pyodbc." + name))
        httpx = self.optional_module("httpx")
        if httpx is None:
            raise RuntimeError("Required import dependency httpx is absent; do not install automatically")
        self.replace(httpx.Client, "send", deny("http", "httpx.Client.send"))
        self.replace(httpx.AsyncClient, "send", deny("http", "httpx.AsyncClient.send"))
        requests = self.optional_module("requests")
        if requests is not None:
            for name in ("request", "send"):
                self.replace(requests.Session, name, deny("http", "requests.Session." + name))
        import urllib.request
        self.replace(urllib.request, "urlopen", deny("http", "urllib.urlopen"))
        self.assert_clean()

    def assert_clean(self):
        if self.forbidden_attempts:
            raise AssertionError("Forbidden attempts recorded (including swallowed exceptions): "
                                 + json.dumps(self.forbidden_attempts))

    def record_cleanup_error(self, phase, exc):
        self.cleanup_errors.append({"phase": phase, "type": type(exc).__name__})
        self.cleanup_exceptions.append(exc)

    def attempt_restore(self, action):
        action["attempted"] = True
        try:
            action["callback"]()
            if action["verify"] is not None and not action["verify"]():
                raise RuntimeError("Restoration verification failed")
        except BaseException as exc:
            self.record_cleanup_error(action["name"], exc)
        else:
            action["succeeded"] = True

    def finish(self):
        if self.cleanup_attempted:
            if self.forbidden_attempts or self.cleanup_errors:
                raise CleanupContractError(self.cleanup_errors, len(self.forbidden_attempts))
            return
        if not self.active:
            return
        try:
            try:
                self.assert_clean()
            except BaseException as exc:
                self.record_cleanup_error("forbidden_check", exc)
        finally:
            # No reporting or assertion can prevent the remaining restoration attempts.
            try:
                imported = list(set(self.module_map) - self.modules_before)
            except BaseException as exc:
                self.record_cleanup_error("module_inventory", exc)
                imported = []
            for name in imported:
                if name == "app" or name.startswith("app.") or name == "pyodbc":
                    action = self.restoration("import:" + name,
                                              lambda name=name: self.module_map.pop(name, None),
                                              lambda name=name: name not in self.module_map)
                    self.module_restorations.append(action)
                    self.attempt_restore(action)
            for action in reversed(self.guard_restorations):
                self.attempt_restore(action)
            for action in reversed(self.state_restorations):
                self.attempt_restore(action)
            self.cleanup_attempted = True
            self.restoration_succeeded = all(a["succeeded"] for a in
                                             self.module_restorations + self.guard_restorations + self.state_restorations)
            self.restoration_succeeded = self.restoration_succeeded and not any(
                e["phase"] != "forbidden_check" for e in self.cleanup_errors)
            self.active = not self.restoration_succeeded

        try:
            self.reporter("OFFLINE_COUNTERS " + json.dumps(COUNTERS, sort_keys=True))
            self.reporter("FORBIDDEN_ACCESS_ATTEMPTS " + str(len(self.forbidden_attempts)))
            self.reporter("NETWORK_ATTEMPTS " + str(sum(a["type"] in {"network", "http", "odbc"} for a in self.forbidden_attempts)))
            self.reporter("GUARD_DEPENDENCIES " + json.dumps(self.library_status, sort_keys=True))
            self.reporter("CLEANUP_STATE " + json.dumps({"attempted": self.cleanup_attempted,
                                                        "restoration_succeeded": self.restoration_succeeded}))
            self.reporter("RESTORATIONS " + json.dumps([
                {key: action[key] for key in ("name", "attempted", "succeeded")}
                for action in self.module_restorations + self.guard_restorations + self.state_restorations]))
        except BaseException as exc:
            self.record_cleanup_error("reporting", exc)
        if self.forbidden_attempts or self.cleanup_errors:
            # An additional unittest cleanup error never rewrites its primary failure.
            raise CleanupContractError(self.cleanup_errors, len(self.forbidden_attempts))


class FakeSql:
    def __init__(self, columns, rows, truncated=False, failures=0):
        self.columns = list(columns)
        self.rows_data = copy.deepcopy(rows)
        self.truncated = truncated
        self.failures = failures
        self.executions = []

    def ping_cached(self):
        return {"status": "ok"}

    def list_tables(self, **kwargs):
        return ["PilotFacts"]

    def schema(self, table, **kwargs):
        return types.SimpleNamespace(schema="dbo", columns=[
            {"name": name, "type": "nvarchar"} for name in self.columns
        ])

    def primary_keys(self, table, **kwargs):
        return []

    def exec_readonly(self, sql, *, params, max_rows, timeout):
        COUNTERS["fake_sql_execution"] += 1
        if self.executions:
            COUNTERS["fake_sql_retry"] += 1
        self.executions.append((sql, list(params), max_rows, timeout))
        if len(self.executions) <= self.failures:
            raise RuntimeError("synthetic SQL failure")
        return {"columns": list(self.columns), "rows": copy.deepcopy(self.rows_data),
                "truncated": self.truncated}


class FakeProvider:
    name = "synthetic-provider"
    model = "synthetic-sql-generator"

    def __init__(self, sql="SELECT value FROM PilotFacts"):
        self.sql = sql
        self.generation_calls = 0
        self.answer_calls = 0

    def generate(self, *args, **kwargs):
        self.generation_calls += 1
        COUNTERS["sql_generation"] += 1
        return types.SimpleNamespace(content=json.dumps({"sql": self.sql, "tables": ["PilotFacts"]}))

    def chat(self, *args, **kwargs):
        self.answer_calls += 1
        COUNTERS["final_answer"] += 1
        return types.SimpleNamespace(content=MODEL_ANSWER, usage=None)


class FakeProviderSelector:
    def __init__(self, provider):
        self.provider = provider

    def get_selected_provider(self, *args, **kwargs):
        return self.provider


class GlobalAnswerContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scope = OfflineScope(vm_approval=APPROVED_VM_RUNTIME)
        cls.addClassCleanup(cls.scope.finish)
        cls.scope.install()  # All guards precede every app import below.
        cls.analytics = importlib.import_module("app.services.sql_analytics")
        cls.safety = importlib.import_module("app.sql.safety")
        cls.scope.assert_clean()

    def setUp(self):
        self.scope.assert_clean()
        self.scope.settings = synthetic_settings()

    def tearDown(self):
        self.scope.assert_clean()  # Cannot pass after an internally swallowed I/O failure.

    def fixture(self, columns, rows, *, truncated=False, failures=0, sql="SELECT value FROM PilotFacts"):
        fake_sql = FakeSql(columns, rows, truncated, failures)
        provider = FakeProvider(sql)
        selector = FakeProviderSelector(provider)
        service = self.analytics.SqlAnalyticsService(self.scope.settings, selector)
        service._sql_client = fake_sql  # SQL I/O boundary only, real handle/validator/masking.
        return service, fake_sql, provider, selector

    def answer(self, columns, rows, **kwargs):
        service, sql, provider, _ = self.fixture(columns, rows, **kwargs)
        payload = service.handle(GLOBAL_QUESTION, request_id="fixture-request", session_id="fixture-session",
                                 deterministic_answer=True)
        self.assertIsNotNone(payload)
        self.assertEqual(provider.answer_calls, 0)
        self.assertEqual(provider.generation_calls, 1)
        self.assertEqual(len(sql.executions), 1)
        self.assertEqual(sql.executions[0][2:], (200, 7))
        return payload

    def cells(self, answer):
        block = answer.split("```text\n", 1)[1].split("\n```", 1)[0]
        return [line.split("\t") for line in block.split("\n")]

    def test_01_positive(self):
        p = self.answer(["value"], [{"value": 17}])
        self.assertEqual(self.cells(p["answer"]), [['"value"'], ["17"]])
        self.assertNotIn("تیکت", p["answer"])

    def test_02_zero(self):
        p = self.answer(["value"], [{"value": 0}])
        self.assertEqual(self.cells(p["answer"])[1], ["0"])
        self.assertNotIn("هیچ ردیفی", p["answer"])

    def test_03_empty_success(self):
        p = self.answer(["value"], [])
        self.assertIn("با موفقیت", p["answer"])
        self.assertIn("هیچ ردیفی", p["answer"])
        self.assertTrue(p["meta"]["query_executed"])
        self.assertEqual(p["meta"]["row_count"], 0)
        self.assertEqual(p["table"]["rows"], [])

    def test_04_null_empty_and_literal(self):
        p = self.answer(["value"], [{"value": v} for v in (None, 0, "", "NULL")])
        self.assertEqual(self.cells(p["answer"])[1:], [["NULL"], ["0"], ['""'], ['"NULL"']])

    def test_05_numeric_fidelity(self):
        values = [9007199254740993, Decimal("12345678901234567890.12345678901234567890"),
                  Decimal("0.000000000000000000000000000001"), 1.2345678901234567]
        p = self.answer(["value"], [{"value": v} for v in values])
        self.assertEqual(self.cells(p["answer"])[1:], [[str(v)] for v in values])
        self.assertEqual(p["table"]["rows"], [{"value": v} for v in values])
        self.assertIsInstance(p["table"]["rows"][1]["value"], Decimal)

    def test_06_real_masking_and_projection(self):
        # This marker is newly invented test data, not a credential.
        marker = "SYNTHETIC_PRIVATE_MARKER_ABC"
        p = self.answer(["text"], [{"text": "password: " + marker, "extra": "EXTRA_KEY_MARKER"}])
        self.assertNotIn(marker, p["answer"])
        self.assertNotIn(marker, p["table"]["rows"][0]["text"])
        self.assertNotIn("EXTRA_KEY_MARKER", p["answer"])
        rendered = json.loads(self.cells(p["answer"])[1][0])
        self.assertEqual(rendered, p["table"]["rows"][0]["text"])

    def test_07_order_and_cell_boundaries(self):
        text = "first\nsecond\t| ``` <script>do_not_execute()</script>\u2028last"
        rows = [{"b": text, "a": 9}, {"b": "second row", "a": 3}]
        p = self.answer(["b", "a"], rows)
        cells = self.cells(p["answer"])
        self.assertEqual(cells[0], ['"b"', '"a"'])
        self.assertEqual([len(row) for row in cells], [2, 2, 2])
        self.assertEqual(json.loads(cells[1][0]), text)
        self.assertEqual(cells[1][1], "9")
        self.assertEqual(cells[2], ['"second row"', "3"])
        self.assertEqual(p["answer"].count("```"), 2)
        self.assertNotIn("اختلاف", p["answer"])
        self.assertNotIn("برنده", p["answer"])

    def test_08_fetch_limit_flag(self):
        for flag in (False, True):
            with self.subTest(truncated=flag):
                p = self.answer(["value"], [{"value": 5}], truncated=flag)
                self.assertEqual("پرچم محدودشدن" in p["answer"], flag)
                self.assertNotIn("ردیف‌های بیشتری", p["answer"])
                self.assertNotIn("truncated", p["meta"])  # No new metadata contract.

    def test_09_display_cut(self):
        for count in (50, 53):
            with self.subTest(received=count):
                p = self.answer(["value"], [{"value": i} for i in range(count)])
                self.assertEqual(self.cells(p["answer"])[1:], [[str(i)] for i in range(50)])
                self.assertEqual(len(p["table"]["rows"]), 50)
                self.assertEqual(p["meta"]["row_count"], count)
                self.assertEqual(p["retrieved_count"], count)
                self.assertEqual("برش نمایشی" in p["answer"], count > 50)
                if count > 50:
                    self.assertIn(f"50 ردیف از {count} ردیف دریافت‌شده", p["answer"])

    def test_10_execution_error_and_retry(self):
        for failures in (1, 2):
            with self.subTest(failures=failures):
                service, sql, provider, _ = self.fixture(["value"], [{"value": 8}], failures=failures)
                p = service.handle(GLOBAL_QUESTION, deterministic_answer=True)
                self.assertEqual(provider.generation_calls, 2)
                self.assertEqual(len(sql.executions), 2)
                self.assertEqual(provider.answer_calls, 0)
                if failures == 1:
                    self.assertTrue(p["meta"]["query_executed"])
                else:
                    self.assertIsNone(p)

    def test_11_real_validator_rejection(self):
        bad = "UPDATE PilotFacts SET value = 1"
        with self.assertRaises(self.safety.UnsafeSqlError):
            self.safety.validate_select(bad)
        self.assertIs(self.analytics.validate_select, self.safety.validate_select)
        service, sql, provider, _ = self.fixture(["value"], [{"value": 1}], sql=bad)
        self.assertIsNone(service.handle(GLOBAL_QUESTION, deterministic_answer=True))
        self.assertEqual(provider.generation_calls, 2)
        self.assertEqual(sql.executions, [])
        self.assertEqual(provider.answer_calls, 0)

    def test_12_default_and_opt_in_service_contract(self):
        # Full HYBRID/ChatService/context/SSE/API coverage is blocked by the no-pipeline-import rule.
        # No fake dispatch, extracted function, skip, or fabricated API/SSE test substitutes for it.
        payloads = []
        for mode in ("default", "explicit_false", "deterministic"):
            with self.subTest(mode=mode):
                service, sql, provider, _ = self.fixture(["value"], [{"value": 19}])
                # Existing positional call contract is retained.
                args = (GLOBAL_QUESTION, "auto", None, None, "fixture-request", "fixture-session", None, None)
                kwargs = {} if mode == "default" else {"deterministic_answer": mode == "deterministic"}
                p = service.handle(*args, **kwargs)
                self.assertIsNotNone(p)
                self.assertEqual(provider.generation_calls, 1)
                self.assertEqual(provider.answer_calls, 0 if mode == "deterministic" else 1)
                self.assertEqual(len(sql.executions), 1)
                if mode == "deterministic":
                    self.assertEqual(self.cells(p["answer"])[1], ["19"])
                else:
                    self.assertEqual(p["answer"], MODEL_ANSWER)
                self.assertEqual(p["kind"], "sql_global")
                self.assertEqual(p["session_id"], "fixture-session")
                self.assertEqual(p["provider"], provider.name)
                self.assertEqual(p["model"], provider.model)
                self.assertEqual(p["table"], {"columns": ["value"], "rows": [{"value": 19}]})
                self.assertIsNone(p["usage"])
                self.assertEqual(p["sources"], [])
                self.assertEqual(p["retrieved_count"], 1)
                self.assertTrue(p["meta"]["query_executed"])
                self.assertEqual(p["meta"]["row_count"], 1)
                self.assertEqual(p["meta"]["request_id"], "fixture-request")
                self.assertEqual(p["meta"]["source_type"], "sql_global")
                self.assertEqual(p["meta"]["tables"], ["PilotFacts"])
                self.assertEqual(p["meta"]["generated_sql"], "SELECT value FROM PilotFacts")
                for duration in (p["elapsed_ms"], p["meta"]["sql_execution_time_ms"]):
                    self.assertIsInstance(duration, int)
                    self.assertGreaterEqual(duration, 0)  # Contract, not speed or timing equality.
                stable = copy.deepcopy(p)
                stable.pop("answer")
                stable.pop("elapsed_ms")
                stable["meta"].pop("sql_execution_time_ms")
                payloads.append(stable)
        self.assertEqual(payloads[0], payloads[1])
        self.assertEqual(payloads[1], payloads[2])


class HarnessCleanupContract(unittest.TestCase):
    """Memory-only fault injection; no guard installation or project import."""
    def scope(self, forbidden=None, reporter=None):
        scope = OfflineScope(forbidden_attempts=[] if forbidden is None else forbidden,
                             reporter=(lambda line: None) if reporter is None else reporter)
        scope.module_map = {}
        scope.modules_before = set()
        scope.active = True  # Synthetic lifecycle; no global state was mutated.
        return scope

    def action(self, scope, name, events, fail=False, verify=None):
        def restore():
            events.append(name)
            if fail:
                raise RuntimeError("synthetic restore failure")
        return scope.restoration(name, restore, verify)

    def test_reporting_occurs_after_all_restorations(self):
        events = []
        scope = self.scope(reporter=lambda line: events.append("report"))
        scope.guard_restorations = [self.action(scope, n, events) for n in ("guard0", "guard1")]
        scope.state_restorations = [self.action(scope, n, events) for n in ("state0", "state1")]
        scope.finish()
        self.assertEqual(events[:4], ["guard1", "guard0", "state1", "state0"])
        self.assertTrue(all(e == "report" for e in events[4:]))
        self.assertTrue(scope.cleanup_attempted)
        self.assertTrue(scope.restoration_succeeded)
        self.assertFalse(scope.active)
        self.assertTrue(all(a["attempted"] and a["succeeded"] for a in
                            scope.guard_restorations + scope.state_restorations))

    def test_report_failure_preserves_completed_restoration(self):
        events = []
        def broken_reporter(line):
            self.assertEqual(events, ["guard", "state"])
            raise RuntimeError("synthetic report failure")
        scope = self.scope(reporter=broken_reporter)
        scope.guard_restorations = [self.action(scope, "guard", events)]
        scope.state_restorations = [self.action(scope, "state", events)]
        with self.assertRaises(CleanupContractError) as raised:
            scope.finish()
        self.assertTrue(scope.cleanup_attempted)
        self.assertTrue(scope.restoration_succeeded)
        self.assertEqual([i["phase"] for i in raised.exception.issues], ["reporting"])
        # A second call cannot erase the first failure or repeat successful callbacks.
        with self.assertRaises(CleanupContractError):
            scope.finish()
        self.assertEqual(events, ["guard", "state"])

    def test_failed_guard_and_state_do_not_stop_remaining_steps(self):
        events = []
        scope = self.scope()
        scope.module_map["app.synthetic"] = object()
        scope.guard_restorations = [self.action(scope, "guard0", events),
                                    self.action(scope, "guard1", events, fail=True),
                                    self.action(scope, "guard2", events)]
        scope.state_restorations = [self.action(scope, "state0", events),
                                    self.action(scope, "state1", events, fail=True)]
        with self.assertRaises(CleanupContractError) as raised:
            scope.finish()
        self.assertEqual(events, ["guard2", "guard1", "guard0", "state1", "state0"])
        self.assertNotIn("app.synthetic", scope.module_map)
        self.assertEqual([i["phase"] for i in raised.exception.issues], ["guard1", "state1"])
        self.assertTrue(scope.cleanup_attempted)
        self.assertFalse(scope.restoration_succeeded)
        self.assertTrue(scope.active)
        self.assertTrue(all(a["attempted"] for a in scope.guard_restorations + scope.state_restorations))

    def test_forbidden_assertion_does_not_prevent_restoration_or_clear_record(self):
        # A local synthetic record, not a real blocked I/O probe or the global log.
        forbidden = [{"type": "synthetic", "method": "sentinel"}]
        original = copy.deepcopy(forbidden)
        events = []
        scope = self.scope(forbidden=forbidden)
        scope.guard_restorations = [self.action(scope, "guard", events)]
        with self.assertRaises(CleanupContractError) as raised:
            scope.finish()
        self.assertEqual(events, ["guard"])
        self.assertIs(scope.forbidden_attempts, forbidden)
        self.assertEqual(forbidden, original)
        self.assertEqual(raised.exception.forbidden_count, 1)
        self.assertEqual(raised.exception.issues[0]["phase"], "forbidden_check")
        self.assertTrue(scope.restoration_succeeded)

    def test_original_unittest_failure_and_cleanup_error_are_both_retained(self):
        events = []
        scope = self.scope()
        scope.guard_restorations = [self.action(scope, "guard", events, fail=True)]
        class SyntheticCase(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                cls.addClassCleanup(scope.finish)
            def test_primary_failure(self):
                self.fail("PRIMARY_SYNTHETIC_FAILURE")
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(SyntheticCase).run(result)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("PRIMARY_SYNTHETIC_FAILURE", result.failures[0][1])
        self.assertIn("CleanupContractError", result.errors[0][1])
        self.assertEqual(events, ["guard"])

    def test_partial_setter_installation_is_journaled_and_restored(self):
        original, replacement = object(), object()
        class SyntheticTarget:
            def __setattr__(self, name, value):
                object.__setattr__(self, name, value)
                if value is replacement:
                    raise RuntimeError("synthetic partial installation")
        target = SyntheticTarget()
        target.hook = original
        scope = self.scope()
        with self.assertRaises(RuntimeError):
            scope.replace(target, "hook", replacement)
        self.assertEqual(len(scope.guard_restorations), 1)
        self.assertIs(target.hook, replacement)
        scope.finish()
        self.assertIs(target.hook, original)
        self.assertTrue(scope.guard_restorations[0]["succeeded"])

    def test_inherited_attribute_shape_is_restored(self):
        original, replacement = object(), object()
        class Parent:
            hook = original
        class Child(Parent):
            pass
        target = Child()
        scope = self.scope()
        scope.replace(target, "hook", replacement)
        scope.finish()
        self.assertNotIn("hook", vars(target))
        self.assertIs(target.hook, original)

    def test_partial_module_installation_is_journaled_and_restored(self):
        replacement = object()
        class SyntheticModules(dict):
            def __setitem__(self, name, value):
                super().__setitem__(name, value)
                if value is replacement:
                    raise RuntimeError("synthetic partial module installation")
        scope = self.scope()
        scope.module_map = SyntheticModules()
        with self.assertRaises(RuntimeError):
            scope.replace_module("app.synthetic", replacement)
        self.assertEqual(len(scope.guard_restorations), 1)
        self.assertIs(scope.module_map["app.synthetic"], replacement)
        scope.finish()
        self.assertNotIn("app.synthetic", scope.module_map)
        self.assertTrue(scope.guard_restorations[0]["succeeded"])
        self.assertTrue(all(a["attempted"] and a["succeeded"] for a in scope.module_restorations))

    def test_verification_failure_is_not_success(self):
        events = []
        scope = self.scope()
        action = self.action(scope, "verification", events, verify=lambda: False)
        scope.guard_restorations = [action]
        with self.assertRaises(CleanupContractError):
            scope.finish()
        self.assertTrue(action["attempted"])
        self.assertFalse(action["succeeded"])
        self.assertFalse(scope.restoration_succeeded)


class HarnessFilePolicyContract(unittest.TestCase):
    """String-path fixtures only: these tests DO NOT attest physical links or a VM."""
    def setUp(self):
        base = os.path.join(os.path.abspath(os.sep), "SYNTHETIC_HARNESS_PATHS")
        self.backend = os.path.join(base, "code", "backend")
        self.runtime = os.path.join(base, "runtime", "python", "Lib")
        self.dependencies = os.path.join(base, "runtime", ".venv", "Lib", "site-packages")
        self.timezone = os.path.join(self.dependencies, "tzdata", "zoneinfo", "Asia", "Tehran")
        self.approval = {"reference": "SYNTHETIC_LEXICAL_FIXTURE_ONLY",
                         "runtime_roots": [self.runtime], "dependency_roots": [self.dependencies],
                         "timezone_files": [self.timezone]}
        self.policy = FileReadPolicy(self.backend, self.approval)

    def test_missing_approval_stops_installation_before_mutation_or_import(self):
        scope = OfflineScope(reporter=lambda line: None)
        before = (list(sys.path), list(sys.meta_path), os.environ, sys.dont_write_bytecode)
        with self.assertRaisesRegex(RuntimeError, "approval is missing"):
            scope.install()
        self.assertFalse(scope.active)
        self.assertEqual(scope.guard_restorations, [])
        self.assertEqual(scope.state_restorations, [])
        self.assertEqual(list(sys.path), before[0])
        self.assertEqual(list(sys.meta_path), before[1])
        self.assertIs(os.environ, before[2])
        self.assertEqual(sys.dont_write_bytecode, before[3])

    def test_invalid_approval_has_no_broad_fallback(self):
        invalid = [None, {}, {**self.approval, "reference": ""},
                   {**self.approval, "runtime_roots": []},
                   {**self.approval, "runtime_roots": ["relative-runtime"]},
                   {**self.approval, "runtime_roots": ["//SYNTHETIC_REMOTE/runtime"]},
                   {**self.approval, "timezone_files": []}]
        if os.name == "nt":
            invalid.append({**self.approval, "runtime_roots": ["\\SYNTHETIC_DRIVE_RELATIVE"]})
        for approval in invalid:
            with self.subTest(approval_shape=type(approval).__name__):
                with self.assertRaises(RuntimeError):
                    FileReadPolicy(self.backend, approval)

    def test_backend_overlap_and_drive_root_are_rejected(self):
        for root in (self.backend, os.path.join(self.backend, ".venv"),
                     os.path.dirname(self.backend), os.path.abspath(os.sep)):
            with self.subTest(root_kind="synthetic"):
                with self.assertRaises(RuntimeError):
                    FileReadPolicy(self.backend, {**self.approval, "dependency_roots": [root]})

    def test_code_is_scoped_to_app_sources_and_this_test(self):
        self.assertTrue(self.policy.allows(os.path.join(self.backend, "app", "services", "fixture.py")))
        self.assertTrue(self.policy.allows(os.path.join(self.backend, "test_sql_global_answer_contract.py")))
        for path in (os.path.join(self.backend, "other_test.py"),
                     os.path.join(self.backend, ".venv", "Lib", "fixture.py"),
                     os.path.join(self.backend, "app", "fixture.json"),
                     os.path.join(self.backend, "app", "fixture.pyc")):
            self.assertFalse(self.policy.allows(path))

    def test_external_runtime_dependency_metadata_and_exact_timezone(self):
        for path in (os.path.join(self.runtime, "fixture.py"),
                     os.path.join(self.dependencies, "fixture", "module.pyc"),
                     os.path.join(self.dependencies, "fixture", "native.pyd"),
                     os.path.join(self.dependencies, "fixture-1.dist-info", "METADATA"), self.timezone):
            self.assertTrue(self.policy.allows(path))
        self.assertFalse(self.policy.allows(os.path.join(self.dependencies, "tzdata", "zoneinfo", "Asia", "OTHER")))
        self.assertFalse(self.policy.allows(os.path.join(self.dependencies, "fixture-1.dist-info", "direct_url.json")))

    def test_sensitive_unknown_and_outside_paths_are_denied(self):
        for path in (os.path.join(self.dependencies, ".env"),
                     os.path.join(self.dependencies, "credentials.py"),
                     os.path.join(self.dependencies, "private_key.pem"),
                     os.path.join(self.backend, "app", "core", "config.py"),
                     os.path.join(self.backend, "app", "data", "fixture.py"),
                     os.path.join(self.dependencies, "golden_dataset.json"),
                     os.path.join(self.dependencies, "unknown.json"),
                     os.path.join(self.runtime + "_other", "fixture.py")):
            self.assertFalse(self.policy.allows(path))
        self.assertFalse(self.policy.allows(7))  # Application file descriptor is not an approved source path.

    def test_all_write_modes_are_denied_even_for_an_allowed_source(self):
        forbidden = []
        scope = OfflineScope(forbidden_attempts=forbidden, reporter=lambda line: None)
        scope.file_policy = self.policy
        source = os.path.join(self.runtime, "fixture.py")
        opened_original = []
        def original(*args, **kwargs):
            opened_original.append(True)
            raise AssertionError("Original file opener must not be called")
        opened = scope.guarded_open(original)
        for mode in ("w", "wb", "a", "x", "r+", "a+", "w+"):
            with self.assertRaises(ForbiddenIO):
                opened(source, mode)
        self.assertEqual(opened_original, [])
        self.assertEqual(len(forbidden), 7)
        self.assertTrue(all(a["type"] == "file_write" for a in forbidden))


if __name__ == "__main__":
    unittest.main(verbosity=2)
