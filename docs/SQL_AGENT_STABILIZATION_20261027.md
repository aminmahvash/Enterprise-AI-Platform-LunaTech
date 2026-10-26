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

## Package 2

Status: verified offline. Package 1 commit: `52403aaaf316dfc03cb05f81c1b14e4465ba96a1`.
Bare names before the entity no longer disappear. Unknown roles clarify before
generation; explicit company/entity combinations fail closed on the existing
unsupported relationship. Existing enabled synthetic customer-count relations
still pass their original fixture tests; no production relationship changed.
Count spelling variants share a semantic decision; monetary «چقدر» is SUM,
subject to the existing currency gate. Root AST projections must contain COUNT
for a count-only request. The previously supported count-plus-latest contract
has an explicit bounded exception, checked by the existing batch shape rules.

`package2-red` ran 6 methods/33 subtests, 12 assertion failures, zero errors.
It reproduced a completed whole-source count after a prefix name, and missing
count/amount distinctions. Name/status/count loss in generation and repair,
Boolean/literal tricks, identical request/snapshot identity, and two concurrent
requests with different filters are covered. These latter pre-existing guards
were already passing and are retained, not described as new fixes.

The initial amount test expected an unapproved currency, but its inherited
fixture explicitly approves a single currency. That expectation was corrected
and the same approved snapshot passed explicitly to the agent; COUNT is still
asserted rejected for the SUM question. Neither production policy nor an
assertion was relaxed to accept COUNT. `package2-final-verified`: 6 methods,
33 subtests, zero failures/errors/skips. Related general/customer/limited
regressions: 46 methods/50 subtests passed in package2-final; only that fixture
mistake failed there. Final focused verification also includes the no-name
open-ticket fixture case.

## Packages 3–4

Pending, in that order. Preserve names/count/status with AST checks, unify
normalization and fail closed on unapproved dates, then investigate Q096
without inventing a cause or a passing reproduction.
