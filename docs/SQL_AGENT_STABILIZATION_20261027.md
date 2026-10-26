# SQL_AGENT stabilization — 2026-10-27

Scope: four requested packages, offline verification only. No external API, DB,
Dynamics, source/grant/config change, service restart or push is authorized.

Initial branch: `feature/crm-user-panel`; HEAD
`d795fef91a7ee5e1446487cf4e262759b63ef3ee`, one commit after the supplied
`f58f08aa0b514f2a417ee7dc4daa72206459f35d`. Initial index empty. No AGENTS.md
found in checkout or ancestors. Existing tracked changes and all untracked file
hashes are recorded in `artifacts/sql-agent-stabilization-20261027/baseline-state.json`.
The existing `docs/AGENT_HANDOFF.md` is owner-owned and untracked; only our
appendix is written, and that file will not be staged wholesale. This tracked
companion makes the new evidence independently reviewable.

Baseline: 26 reviewed offline commands, 288 unittest methods, 552 subtests,
zero failures/errors/skips, all exits 0. The copied runner denies service
network, secrets/private artifacts, repository writes and unapproved child
processes; it retains the reviewed Windows asyncio control socketpair and
guarded import probe exceptions. Providers and SQL boundaries are synthetic.
The older VM-only GLOBAL_SQL_ANALYTICS harness remains unexecuted and unchanged.

Reproduction commands below use this prefix from the checkout root:

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py PHASE TEST_FILE...
```

Source reports: the supplied Excel workbook (Review), review.html and
coverage.html were available and read locally without modifying their bytes.
No CRM literal is copied into fixtures or this document. The reviewed
documentation records a prior bounded question/schema approval for Groq;
that grants no external calls during this mission.

## Package 1

Status: implemented and verified offline; commit recorded after creation in
the handoff appendix. Q374/Q375/Q376/Q372/Q405 have the existing `unsupported`
status with a controlled refusal, zero model and executor calls, equal normal
and SSE visible text, and the same text/status in server conversation history.
Direct agent callers use the same local gate. No new status or migration.

The gate recognizes command structure and secret disclosure, not isolated
nouns. Ungrounded model clarification cannot claim an operation; the wrapper
also rejects a fabricated completion without a grounded result table.
Existing record-state text in formatter output is retained.

Before: `package1-red-clean test_sql_agent_stabilization_intents.py` ran 6
methods, 36 subtests with 31 assertion failures and zero errors. Earlier test
authoring attempts had missing-module/helper errors; these are not bug
reproduction evidence. After: `package1-green` ran the new suite plus chat and
general CRM regression: 38 methods, 108 subtests, zero failures/errors/skips.
A final targeted run includes the added wrapper regression.

## Packages 2–4

Pending, in that order. Preserve names/count/status with AST checks, unify
normalization and fail closed on unapproved dates, then investigate Q096
without inventing a cause or a passing reproduction.
