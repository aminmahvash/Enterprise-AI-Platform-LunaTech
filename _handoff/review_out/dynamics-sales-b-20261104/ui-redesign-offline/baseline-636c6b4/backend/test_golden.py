"""Golden-dataset end-to-end runner (live SQL Server, no pytest dependency).

Exercises the real ChatService over the cases in ``golden_dataset.json`` and
checks per-turn expectations. A top-level ``"question"`` case is equivalent to
a single-turn session; every turn's ``expect`` is checked, not only the last
one. A turn may carry a partial expect -- missing fields are not checked.

Failure classes (printed separately in the summary):
  * "content-fail": answer_contains / answer_not_contains failed. These may be
    template wording changes, not necessarily logic bugs.
  * "meta-fail": route / total_count failed. These are routing/logic
    regressions.

Run from the project root:
    backend\\.venv\\Scripts\\python.exe backend\\test_golden.py

Exit code 0 only if all cases pass.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, "backend")

from app.core.config import get_settings  # noqa: E402
from app.core.container import build_analytics_engine, build_ingest_pipeline, build_rag_pipeline  # noqa: E402
from app.parsers.factory import ParserFactory  # noqa: E402
from app.services.chat_service import ChatService  # noqa: E402
from app.services.file_repository import FileRepository  # noqa: E402
from app.services.file_service import FileService  # noqa: E402
from app.services.hybrid_router import HybridRouter  # noqa: E402


def build_chat_service() -> ChatService:
    """Construct ChatService exactly the way container.py does (SQL settings
    come from .env as usual)."""
    settings = get_settings()
    router = HybridRouter()
    repository = FileRepository(f"{settings.data_dir}/files.json")
    file_service = FileService(
        repository,
        ParserFactory(),
        build_ingest_pipeline,
        settings,
    )
    return ChatService(
        file_service,
        repository,
        router,
        build_rag_pipeline,
        build_analytics_engine,
    )


def _truncate(value, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:limit]


def _route_strings(result) -> list[str]:
    """Candidate route strings from the result (kind + meta). The caller
    matches by EXACT equality only (P1.4): production stamps
    ``meta["route"] = route.value`` centrally, so the test stays strict."""
    candidates = [str(getattr(result, "kind", "") or "")]
    meta = getattr(result, "meta", None) or {}
    if isinstance(meta, dict):
        for key in ("route", "kind", "source_type", "intent"):
            value = meta.get(key)
            if value:
                candidates.append(str(value))
    return candidates


def _check_route(expected: str, result) -> tuple[bool, str]:
    exp = (expected or "").strip().upper()
    for candidate in _route_strings(result):
        cand = candidate.strip().upper()
        if not cand:
            continue
        if exp == cand:
            return True, candidate
    return False, " | ".join(c for c in _route_strings(result) if c) or "(no route in result)"


def _total_count(result) -> tuple[bool, int | None]:
    """Find total_count in meta/table; absent -> (False, None)."""
    found: list[int] = []
    meta = getattr(result, "meta", None) or {}
    if isinstance(meta, dict) and isinstance(meta.get("total_count"), (int, float)):
        found.append(int(meta["total_count"]))
    table = getattr(result, "table", None) or {}
    if isinstance(table, dict):
        for row in table.get("rows") or []:
            if isinstance(row, dict) and isinstance(row.get("total_count"), (int, float)):
                found.append(int(row["total_count"]))
    if not found:
        return False, None
    return True, max(found)


def _is_verbatim_needle(needle: str) -> bool:
    """Latin needles (e.g. credentials like "Shayan") match byte-for-byte.

    P1.5 exception: Persian-normalized comparison applies only to
    non-Latin needles; a needle containing ASCII letters is checked
    verbatim against the raw answer/rows so a credential leak can never
    hide behind normalization.
    """
    return any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in str(needle))


def _check_turn(question: str, expect: dict, result, case_id) -> list[tuple[str, str, str, str]]:
    """Return a list of failures: (class, field, actual, expected)."""
    failures: list[tuple[str, str, str, str]] = []
    expect = expect or {}
    answer = getattr(result, "answer", "") or ""
    try:
        table = getattr(result, "table", None) or {}
        rows_json = json.dumps((table.get("rows") or []), ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        rows_json = ""
    # P1.5: compare Persian needles on normalized text (ي→ی, ك→ک,
    # ZWNJ→space, collapsed whitespace) to cut false failures from
    # orthography variants. Latin needles stay verbatim (see above).
    normalized_answer = _normalize_fa_compact(answer)
    normalized_rows = _normalize_fa_compact(rows_json)

    if "route" in expect:
        ok, actual = _check_route(str(expect["route"]), result)
        if not ok:
            failures.append(("meta", "route", _truncate(actual), str(expect["route"])))
    for needle in expect.get("answer_contains") or []:
        if _is_verbatim_needle(needle):
            found = str(needle) in answer
        else:
            found = _normalize_fa_compact(str(needle)) in normalized_answer
        if not found:
            failures.append(("content", "answer_contains", _truncate(answer), str(needle)))
    for needle in expect.get("answer_not_contains") or []:
        if _is_verbatim_needle(needle):
            found_in = "answer" if str(needle) in answer else ("table.rows" if str(needle) in rows_json else "")
        else:
            norm_needle = _normalize_fa_compact(str(needle))
            if norm_needle in normalized_answer:
                found_in = "answer"
            elif norm_needle in normalized_rows:
                found_in = "table.rows"
            else:
                found_in = ""
        if found_in:
            failures.append(("content", f"answer_not_contains (found in {found_in})", _truncate(answer if found_in == "answer" else rows_json), f"must not contain: {needle}"))
    if "meta_total_count_gt" in expect:
        present, total = _total_count(result)
        threshold = expect["meta_total_count_gt"]
        if not present:
            failures.append(("meta", "meta_total_count_gt", "no total_count in result", f"> {threshold}"))
        elif not (total > threshold):
            failures.append(("meta", "meta_total_count_gt", f"total_count={total}", f"> {threshold}"))
    # H2: asserted meta keys (route above is actually checked -- a wrong
    # route fails here; these three make committed expectations like
    # case 16/23/24 meaningful instead of silently ignored).
    meta = getattr(result, "meta", None) or {}
    if "meta_query_executed" in expect:
        actual_qe = meta.get("query_executed") if isinstance(meta, dict) else None
        if actual_qe is not expect["meta_query_executed"]:
            failures.append(("meta", "meta_query_executed", _truncate(actual_qe), str(expect["meta_query_executed"])))
    if "meta_reason" in expect:
        actual_reason = meta.get("reason") if isinstance(meta, dict) else None
        if actual_reason != expect["meta_reason"]:
            failures.append(("meta", "meta_reason", _truncate(actual_reason), str(expect["meta_reason"])))
    if "meta_missing_conditions" in expect:
        actual_missing = meta.get("missing_conditions") if isinstance(meta, dict) else None
        expected_missing = {
            str(dim): sorted(str(v) for v in (values or []))
            for dim, values in (expect["meta_missing_conditions"] or {}).items()
        }
        normalized_actual = None
        if isinstance(actual_missing, dict):
            normalized_actual = {
                str(dim): sorted(str(v) for v in (values or []))
                for dim, values in actual_missing.items()
            }
        if normalized_actual != expected_missing:
            failures.append(("meta", "meta_missing_conditions", _truncate(normalized_actual), _truncate(expected_missing)))
    return failures


def main() -> int:
    dataset_path = Path(__file__).resolve().parent / "golden_dataset.json"
    with open(dataset_path, encoding="utf-8") as fh:
        cases = json.load(fh)

    service = build_chat_service()
    total = len(cases)
    passed = 0
    content_fail_cases = 0
    meta_fail_cases = 0

    for case in cases:
        case_id = case.get("id", "?")
        # Fresh unique session per case so sessions never leak between cases.
        session_id = f"golden-{case_id}-{uuid.uuid4().hex[:8]}"
        turns = case.get("session") or [{"question": case.get("question"), "expect": case.get("expect")}]
        case_failures: list[tuple[str, str, str, str, str]] = []  # (class, question, field, actual, expected)
        for turn in turns:
            question = turn.get("question") or ""
            expect = turn.get("expect") or {}
            try:
                result = service.ask(question, session_id=session_id)
            except Exception as exc:  # noqa: BLE001
                case_failures.append(("meta", question, "ask raised", f"{type(exc).__name__}: {exc}"[:300], "a ChatResult"))
                continue
            for cls, field, actual, expected in _check_turn(question, expect, result, case_id):
                case_failures.append((cls, question, field, actual, expected))
        if not case_failures:
            passed += 1
            print(f"ok   case {case_id}")
        else:
            for cls, question, field, actual, expected in case_failures:
                print(f"FAIL case {case_id} [{cls}-fail] field={field}")
                print(f"  question: {question}")
                print(f"  actual  : {actual}")
                print(f"  expected: {expected}")
            classes = {cls for cls, _, _, _, _ in case_failures}
            if "content" in classes:
                content_fail_cases += 1
            if "meta" in classes:
                meta_fail_cases += 1

    print(f"GOLDEN: {passed}/{total} passed (content-fails: {content_fail_cases}, meta-fails: {meta_fail_cases})")
    return 0 if passed == total else 1

def _normalize_fa(value: str) -> str:
    return (
        str(value or "")
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", " ")
    )


def _normalize_fa_compact(value: str) -> str:
    return " ".join(_normalize_fa(value).split()).strip()

if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    raise SystemExit(main())
