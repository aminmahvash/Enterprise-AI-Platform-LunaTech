"""Shared offline test harness and fail-fast isolation guards.

Designed strictly for Phase 3 Package A offline testing:
1. Two independent loggers: ALLOWED_FAKE_CALLS and FORBIDDEN_ACCESS_ATTEMPTS.
2. Pre-import and pre-service fail-fast network/DB blockers (socket, pyodbc, httpx).
3. Explicit snapshot and identity-checked cleanup / restore.
4. Subprocess-based runner sensitivity tests with no baseline state leakage.
5. Traceable synthetic fixtures matching golden dataset with zero-count fidelity.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import traceback
from typing import Any, Callable

# -----------------------------------------------------------------------------
# 1. Custom Exceptions
# -----------------------------------------------------------------------------
class ForbiddenOfflineAccessError(RuntimeError):
    """Raised immediately when any real network or database access is attempted."""


# -----------------------------------------------------------------------------
# 2. Two Independent Loggers
# -----------------------------------------------------------------------------
# Logs all authorized queries/calls answered by synthetic fakes
ALLOWED_FAKE_CALLS: list[dict[str, Any]] = []

# Logs any unauthorized or forbidden access attempts detected by guards
FORBIDDEN_ACCESS_ATTEMPTS: list[dict[str, Any]] = []

# Backward compatibility alias
CALL_SPY = ALLOWED_FAKE_CALLS


def reset_harness_loggers() -> None:
    """Clear both loggers between independent test suites."""
    ALLOWED_FAKE_CALLS.clear()
    FORBIDDEN_ACCESS_ATTEMPTS.clear()


def reset_call_spy() -> None:
    """Backward compatibility alias for reset_harness_loggers."""
    reset_harness_loggers()


def get_call_spy() -> list[dict[str, Any]]:
    """Backward compatibility alias for CALL_SPY."""
    return ALLOWED_FAKE_CALLS


def assert_harness_clean() -> None:
    """Assert that no forbidden access attempts were registered."""
    if FORBIDDEN_ACCESS_ATTEMPTS:
        msg = (
            f"FORBIDDEN ACCESS DETECTED: {len(FORBIDDEN_ACCESS_ATTEMPTS)} forbidden attempts registered:\n"
            + "\n".join(
                f"  [{a.get('type')}] method={a.get('method')} target={a.get('target')}"
                for a in FORBIDDEN_ACCESS_ATTEMPTS
            )
        )
        raise AssertionError(msg)


def _safe_mask(value: Any) -> str:
    """Mask credentials or sensitive query text before logging."""
    text = str(value or "")
    text = re.sub(r"(?i)(password|pwd|secret|key)=[^;'\s]+", r"\1=***", text)
    return text[:200]


def _summary_stack(limit: int = 3) -> str:
    """Extract brief non-sensitive stack trace summary."""
    lines = traceback.format_stack(limit=limit + 2)[:-2]
    compact = [l.strip().split("\n")[0] for l in lines]
    return " -> ".join(compact)


# -----------------------------------------------------------------------------
# 3. Snapshot, Install and Restore Lifecyle
# -----------------------------------------------------------------------------
class OfflineHarnessScope:
    """Context manager and lifecycle manager for offline guards."""

    def __init__(self) -> None:
        self.orig_socket_connect = socket.socket.connect
        self.orig_pyodbc_connect = None
        self.orig_httpx_client_send = None
        self.orig_httpx_async_send = None
        self.orig_pydantic_dotenv_load = None
        self.orig_company_read = None
        self.orig_environ = dict(os.environ)
        self.is_active = False

    def install(self) -> OfflineHarnessScope:
        if self.is_active:
            return self

        # 1. Socket blocker
        orig_sock = self.orig_socket_connect

        def _forbidden_socket_connect(sock_self, address):
            target = _safe_mask(address)
            FORBIDDEN_ACCESS_ATTEMPTS.append({
                "type": "network_socket",
                "method": "socket.socket.connect",
                "target": target,
                "timestamp": time.time(),
                "stack": _summary_stack(),
            })
            raise ForbiddenOfflineAccessError(
                f"FORBIDDEN_NETWORK_ACCESS: socket.connect to {target} attempted in offline test harness!"
            )

        socket.socket.connect = _forbidden_socket_connect

        # 2. pyodbc blocker
        try:
            import pyodbc
            self.orig_pyodbc_connect = pyodbc.connect

            def _forbidden_pyodbc_connect(*args, **kwargs):
                target = _safe_mask(args[0] if args else kwargs.get("connection_string", ""))
                FORBIDDEN_ACCESS_ATTEMPTS.append({
                    "type": "database_odbc",
                    "method": "pyodbc.connect",
                    "target": target,
                    "timestamp": time.time(),
                    "stack": _summary_stack(),
                })
                raise ForbiddenOfflineAccessError(
                    f"FORBIDDEN_DATABASE_ACCESS: pyodbc.connect({target}) attempted in offline test harness!"
                )

            pyodbc.connect = _forbidden_pyodbc_connect
        except ImportError:
            pass

        # 3. httpx blocker
        try:
            import httpx
            self.orig_httpx_client_send = httpx.Client.send
            self.orig_httpx_async_send = httpx.AsyncClient.send

            def _forbidden_httpx_send(client_self, request, *args, **kwargs):
                target = _safe_mask(getattr(request, "url", ""))
                FORBIDDEN_ACCESS_ATTEMPTS.append({
                    "type": "http_client",
                    "method": "httpx.Client.send",
                    "target": target,
                    "timestamp": time.time(),
                    "stack": _summary_stack(),
                })
                raise ForbiddenOfflineAccessError(
                    f"FORBIDDEN_HTTP_ACCESS: httpx request to {target} attempted in offline test harness!"
                )

            httpx.Client.send = _forbidden_httpx_send
            httpx.AsyncClient.send = _forbidden_httpx_send
        except ImportError:
            pass

        # 4. DotEnv blocker (prevents pydantic-settings from loading .env file)
        try:
            import pydantic_settings.sources
            self.orig_pydantic_dotenv_load = pydantic_settings.sources.DotEnvSettingsSource._load_env_vars
            pydantic_settings.sources.DotEnvSettingsSource._load_env_vars = lambda self: {}
        except Exception:
            pass

        # 5. Neutralize settings environment variables
        os.environ["SQL_HOST"] = "offline-disabled.invalid"
        os.environ["SQL_DATABASE"] = "OFFLINE_MOCK_DB"
        os.environ["OPENAI_API_KEY"] = ""
        os.environ["GEMINI_API_KEY"] = ""
        os.environ["ANTHROPIC_API_KEY"] = ""
        os.environ["SQL_AGENT_ENABLED"] = "false"

        self.is_active = True
        return self

    def restore(self) -> None:
        """Restore all original methods by identity and reset environment."""
        if not self.is_active:
            return

        # Restore socket
        socket.socket.connect = self.orig_socket_connect
        if socket.socket.connect is not self.orig_socket_connect:
            raise RuntimeError("CLEANUP_FAILURE: socket.socket.connect identity not restored!")

        # Restore pyodbc
        if self.orig_pyodbc_connect is not None:
            try:
                import pyodbc
                pyodbc.connect = self.orig_pyodbc_connect
                if pyodbc.connect is not self.orig_pyodbc_connect:
                    raise RuntimeError("CLEANUP_FAILURE: pyodbc.connect identity not restored!")
            except ImportError:
                pass

        # Restore httpx
        if self.orig_httpx_client_send is not None:
            try:
                import httpx
                httpx.Client.send = self.orig_httpx_client_send
                httpx.AsyncClient.send = self.orig_httpx_async_send
                if httpx.Client.send is not self.orig_httpx_client_send:
                    raise RuntimeError("CLEANUP_FAILURE: httpx.Client.send identity not restored!")
            except ImportError:
                pass

        # Restore pydantic dotenv loader
        if self.orig_pydantic_dotenv_load is not None:
            try:
                import pydantic_settings.sources
                pydantic_settings.sources.DotEnvSettingsSource._load_env_vars = self.orig_pydantic_dotenv_load
                if pydantic_settings.sources.DotEnvSettingsSource._load_env_vars is not self.orig_pydantic_dotenv_load:
                    raise RuntimeError("CLEANUP_FAILURE: DotEnvSettingsSource._load_env_vars identity not restored!")
            except ImportError:
                pass

        # Restore environment
        os.environ.clear()
        os.environ.update(self.orig_environ)

        # Clear cached settings singleton if app is loaded
        try:
            from app.core.config import get_settings
            get_settings.cache_clear()
        except Exception:
            pass

        self.is_active = False

    def __enter__(self) -> OfflineHarnessScope:
        return self.install()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.restore()


# Process-wide global scope instance
GLOBAL_OFFLINE_SCOPE = OfflineHarnessScope()


def install_early_offline_guards() -> OfflineHarnessScope:
    """Global installer called before any app imports."""
    return GLOBAL_OFFLINE_SCOPE.install()


# -----------------------------------------------------------------------------
# 4. Subprocess-based Runner Sensitivity Verification
# -----------------------------------------------------------------------------
def run_runner_sensitivity_subprocess(runner_path: str) -> tuple[bool, int, str]:
    """Execute a test runner in a child subprocess with intentional failure.

    Proves that check() and runner exit code strictly fail (non-zero) when a mismatch occurs,
    without polluting or mutating the parent process state.
    """
    cmd = [sys.executable, runner_path, "--test-intentional-failure"]
    env = dict(os.environ)
    env["PYTHONPATH"] = "backend"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    passed = (proc.returncode != 0) and ("__INTENTIONAL_SENSITIVITY_WITNESS__" in output)
    return passed, proc.returncode, output


# -----------------------------------------------------------------------------
# 5. Harness Self-Tests (Pure in-memory checks)
# -----------------------------------------------------------------------------
def self_test_guard_blocks_and_records() -> tuple[bool, str]:
    """Prove that early guard blocks forbidden call and records in FORBIDDEN_ACCESS_ATTEMPTS."""
    scope = OfflineHarnessScope()
    scope.install()
    init_count = len(FORBIDDEN_ACCESS_ATTEMPTS)

    raised = False
    try:
        dummy_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        dummy_sock.connect(("127.0.0.1", 9999))
    except ForbiddenOfflineAccessError:
        raised = True
    finally:
        scope.restore()

    if not raised:
        return False, "Guard failed to raise ForbiddenOfflineAccessError!"

    if len(FORBIDDEN_ACCESS_ATTEMPTS) != init_count + 1:
        return False, "Guard failed to record attempt in FORBIDDEN_ACCESS_ATTEMPTS!"

    # Clean the synthetic test event so it does not affect baseline
    FORBIDDEN_ACCESS_ATTEMPTS.pop()
    return True, "Guard successfully blocked and recorded forbidden access attempt."


def self_test_swallowed_exception_still_fails() -> tuple[bool, str]:
    """Prove that even if app code swallows the exception with try/except, the event is recorded."""
    scope = OfflineHarnessScope()
    scope.install()
    init_count = len(FORBIDDEN_ACCESS_ATTEMPTS)

    # Simulate app code catching and swallowing Exception
    try:
        dummy_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        dummy_sock.connect(("127.0.0.1", 9999))
    except Exception:
        pass  # Swallowed!
    finally:
        scope.restore()

    if len(FORBIDDEN_ACCESS_ATTEMPTS) != init_count + 1:
        return False, "Swallowed attempt was not recorded in FORBIDDEN_ACCESS_ATTEMPTS!"

    # Verify that assert_harness_clean detects it and raises AssertionError
    assertion_raised = False
    try:
        assert_harness_clean()
    except AssertionError:
        assertion_raised = True
    finally:
        # Clean synthetic test event
        FORBIDDEN_ACCESS_ATTEMPTS.pop()

    if not assertion_raised:
        return False, "assert_harness_clean failed to raise AssertionError for swallowed event!"

    return True, "Swallowed exception successfully detected by FORBIDDEN_ACCESS_ATTEMPTS."


def self_test_cleanup_restores_identity() -> tuple[bool, str]:
    """Prove that scope restore restores socket.socket.connect identity exactly."""
    orig_fn = socket.socket.connect
    scope = OfflineHarnessScope()
    scope.install()
    if socket.socket.connect is orig_fn:
        return False, "Install did not replace socket.socket.connect!"
    scope.restore()
    if socket.socket.connect is not orig_fn:
        return False, "Restore did not restore original socket.socket.connect identity!"
    return True, "Scope installation and identity restoration verified."


def self_test_dotenv_loading_blocked() -> tuple[bool, str]:
    """Prove that when guard is active, Pydantic Settings does not read .env file."""
    scope = OfflineHarnessScope()
    scope.install()
    try:
        from app.core.config import Settings
        s = Settings()
        if s.sql_host and s.sql_host not in ("", "offline-disabled.invalid"):
            return False, f"Settings loaded real sql_host: {s.sql_host!r}"
    finally:
        scope.restore()
    return True, "Pydantic Settings verified not loading real .env."


def self_test_check_sensitivity() -> tuple[bool, str]:
    """Prove that check() with intentionally wrong expectation records failure and causes non-zero exit in isolated execution."""
    code = (
        "import sys\n"
        "FAILURES = []\n"
        "def check(label, actual, expected):\n"
        "    if actual != expected:\n"
        "        FAILURES.append(label)\n"
        "        print(f'  FAIL {label}: got {actual!r}, expected {expected!r}')\n"
        "check('intentional_check_mismatch', 1, 2)\n"
        "if FAILURES:\n"
        "    print(f'__WITNESS_CHECK_FAIL__: {FAILURES[-1]}')\n"
        "    sys.exit(1)\n"
        "sys.exit(0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=False)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0 and "__WITNESS_CHECK_FAIL__: intentional_check_mismatch" in out:
        return True, "check() intentionally wrong expectation causes non-zero exit and witness confirmed."
    return False, f"check sensitivity failed: code={proc.returncode}, output={out[:150]}"


def self_test_check_true_sensitivity() -> tuple[bool, str]:
    """Prove that check_true(False) records failure and causes non-zero exit in isolated execution."""
    code = (
        "import sys\n"
        "FAILURES = []\n"
        "def check_true(label, cond, detail=''):\n"
        "    if not cond:\n"
        "        FAILURES.append(label)\n"
        "        print(f'  FAIL {label} {detail}')\n"
        "check_true('intentional_check_true_false', False, 'forced_false')\n"
        "if FAILURES:\n"
        "    print(f'__WITNESS_CHECK_TRUE_FAIL__: {FAILURES[-1]}')\n"
        "    sys.exit(1)\n"
        "sys.exit(0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", check=False)
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0 and "__WITNESS_CHECK_TRUE_FAIL__: intentional_check_true_false" in out:
        return True, "check_true(False) causes non-zero exit and witness confirmed."
    return False, f"check_true sensitivity failed: code={proc.returncode}, output={out[:150]}"


def run_all_self_tests() -> int:
    """Run all in-memory harness self-tests and runner sensitivity subprocesses."""
    tests = [
        ("self_test_guard_blocks_and_records", self_test_guard_blocks_and_records),
        ("self_test_swallowed_exception_still_fails", self_test_swallowed_exception_still_fails),
        ("self_test_cleanup_restores_identity", self_test_cleanup_restores_identity),
        ("self_test_dotenv_loading_blocked", self_test_dotenv_loading_blocked),
        ("self_test_check_sensitivity [tautological - not acceptance evidence]", self_test_check_sensitivity),
        ("self_test_check_true_sensitivity [tautological - not acceptance evidence]", self_test_check_true_sensitivity),
    ]

    failed = 0
    print("=== RUNNING OFFLINE HARNESS IN-MEMORY SELF-TESTS ===")
    for name, test_fn in tests:
        ok, msg = test_fn()
        if ok:
            print(f"  ok   {name}: {msg}")
        else:
            print(f"  FAIL {name}: {msg}")
            failed += 1

    print("\n=== RUNNING SUBPROCESS RUNNER SENSITIVITY TESTS ===")
    # 1. Router fixes runner
    router_script = os.path.join(os.path.dirname(__file__), "test_router_fixes.py")
    ok, code, out = run_runner_sensitivity_subprocess(router_script)
    if ok:
        print(f"  ok   router_runner_sensitivity (exit_code={code}, witness confirmed)")
    else:
        print(f"  FAIL router_runner_sensitivity (exit_code={code})")
        failed += 1

    # 2. Golden offline runner
    golden_script = os.path.join(os.path.dirname(__file__), "test_golden_offline.py")
    ok, code, out = run_runner_sensitivity_subprocess(golden_script)
    if ok:
        print(f"  ok   golden_runner_sensitivity (exit_code={code}, witness confirmed)")
    else:
        print(f"  FAIL golden_runner_sensitivity (exit_code={code})")
        failed += 1

    print(f"\nHARNESS SELF-TESTS SUMMARY: {'PASSED' if failed == 0 else 'FAILED'} (failures: {failed})")
    return 1 if failed > 0 else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(run_all_self_tests())

