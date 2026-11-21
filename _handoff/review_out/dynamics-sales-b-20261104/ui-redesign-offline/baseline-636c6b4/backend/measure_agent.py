"""Measure the SQL-Agent SQL-construction path (NOT run by default).

Runs 5 fixed questions (fill in QUESTIONS below) through ONLY the agent's
SQL-construction LLM call(s) against the real provider. For every LLM call
it prints: input/output token counts, total time (and time-to-first-token,
which for the non-streaming generate endpoint equals total time).

It prints the generated SQL text but NEVER executes it (the executor/DB is
never touched) and never prints execution results.

Run (owner, needs the real model server):
    backend\\.venv\\Scripts\\python.exe backend\\measure_agent.py
"""

from __future__ import annotations

import sys
import time
import uuid

sys.path.insert(0, "backend")

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

# ---------------------------------------------------------------------------
# Owner: fill in the 5 fixed questions here (Persian, as users would ask).
# ---------------------------------------------------------------------------
QUESTIONS: list[str] = [
    "سؤال ۱ (مالک پر می‌کند)",
    "سؤال ۲ (مالک پر می‌کند)",
    "سؤال ۳ (مالک پر می‌کند)",
    "سؤال ۴ (مالک پر می‌کند)",
    "سؤال ۵ (مالک پر می‌کند)",
]


def _usage_numbers(usage, fallback_in_chars: int):
    """Real usage counts when the provider reports them, else char-based."""
    if isinstance(usage, dict):
        tokens_in = usage.get("prompt_eval_count")
        tokens_out = usage.get("eval_count")
        if tokens_in is not None or tokens_out is not None:
            return tokens_in, tokens_out, "reported"
    return fallback_in_chars, None, "chars-estimate"


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Measure SQL-Agent construction calls.")
    parser.add_argument("--twice", action="store_true",
                        help="Run each question twice back-to-back and print both "
                             "times (prefix-cache effect). Nothing else changes.")
    args = parser.parse_args()
    repetitions = 2 if args.twice else 1
    from app.core.config import get_settings
    from app.sql_agent.agent import SqlAgent
    from app.sql_agent.log import SqlAgentRunLog

    settings = get_settings()
    agent = SqlAgent(settings=settings)  # real router/provider; executor unused
    print(f"provider_mode={settings.sql_agent_provider_mode} "
          f"sql_max_tokens={settings.sql_agent_sql_max_tokens} "
          f"repair_max_tokens={settings.sql_agent_repair_max_tokens}")
    for qi, question in enumerate(QUESTIONS, start=1):
        if question.startswith("سؤال "):
            print(f"\n[Q{qi}] SKIPPED (placeholder not filled by owner)")
            continue
        print(f"\n[Q{qi}] {question[:80]}")
        run_log = SqlAgentRunLog(question=question, session_id=f"measure-{uuid.uuid4().hex[:8]}",
                                 request_id=f"measure-q{qi}")
        provider = agent._provider(settings.sql_agent_provider_mode or "auto", question)
        print(f"  provider={getattr(provider, 'name', '?')} "
              f"model={getattr(provider, 'model', '?')}")
        # Construction path only: replicate _call_generate's single LLM call
        # (system prompt + question) without validation/execution/repair.
        from app.sql_agent import prompts as _prompts
        from app.sql_agent.agent import _today_context
        today_g, today_j = _today_context()
        system = _prompts.build_system_prompt(today_g, today_j, "ندارد")
        n_calls = 0
        for rep in range(1, repetitions + 1):
            t0 = time.perf_counter()
            resp = provider.generate(
                question, system=system,
                max_tokens=settings.sql_agent_sql_max_tokens, json_mode=True)
            dt = time.perf_counter() - t0
            n_calls += 1
            tokens_in, tokens_out, how = _usage_numbers(getattr(resp, "usage", None), len(system) + len(question))
            # First-token time is not observable on the non-streaming endpoint;
            # total time is reported for both, labeled.
            print(f"  call #{n_calls} rep={rep}/{repetitions} stage=generate tokens_in={tokens_in} ({how}) "
                  f"tokens_out={tokens_out} t_first≈t_total={dt:.2f}s t_total={dt:.2f}s")
        content = resp.content or ""
        print(f"  output_chars={len(content)}")
        try:
            from app.sql_agent.agent import _extract_json
            parsed = _extract_json(content)
            sqls = (parsed or {}).get("sql") or [] if isinstance(parsed, dict) else []
        except Exception:  # noqa: BLE001
            sqls = []
        for s in sqls:
            print(f"  SQL: {s[:400]}")
        _ = run_log  # run log kept in memory only; nothing written, nothing executed
    print("\nDONE (no SQL was executed; no results fetched)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
