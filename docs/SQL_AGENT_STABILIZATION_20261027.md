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

## Package 3

Status: verified offline. Package 2 commit: `a2dd6a7b0535fcaae15545f2f269f57f29d3b649`.
Routing, intent, semantic parsing and timefilter use the same dependency-free
Persian normalization (ي/ى/ی, ك/ک, Persian/Arabic digits, spaces/ZWNJ and the
previously supported Persian hyphens). No ة conversion. Original question and
literal names remain unchanged, including Arabic letters/digits inside names.

Q357: the Arabic spelling previously selected a date count template while
timefilter missed yesterday. Both spellings now preserve list intent and the
effective range; a date list no longer inherits a singular latest-record cap.
The active production catalog still has unconfirmed storage timezone. Both
variants therefore clarify with **zero model/SQL calls**. Only a synthetic
UTC-approved fixture exercises actual bounded reads: CreatedOn, Tehran
calendar-day boundaries converted to naive UTC, inclusive start/exclusive end.
Today, yesterday and this month use the existing calendar contract; an
unresolved phrase such as previous week stops instead of using an unfiltered
query or a UI fallback. This does not activate a new production date basis.

The immutable semantic request now carries the exact resolved date bounds;
generation and repair receive that same object. Root WHERE Boolean implication
must prove both boundaries. OR, missing/swapped/weakened boundaries fail before
execution. The legacy parameter binder also proves the AST before replacing
literals. Direct agent requests with unresolved/unapproved dates stop before
the provider. Temporal words in quoted names, a company named «دیروز», and
explanatory questions are not treated as record-selection dates.

Before: `package3-red`, 7 methods/14 subtests, 14 assertion failures, zero errors.
After: `package3-final`, 55 methods/168 subtests across five suites, zero
failures/errors/skips, including fixed UTC instants around Tehran midnight,
prepared fixture boundary rows and simultaneous requests with different ranges.
An existing out-of-schema financial clarification regressed after the earlier
bare-name tightening; its unsupported metric is now stopped with the existing
out-of-schema message, never interpreted as a name or executed as COUNT.
No old test assertion was changed or skipped.

Owner decision needed before a production date read: whether yesterday means
the previous Tehran day of record creation; confirm each date column, UTC/local
storage, conversion, half-open boundaries and relevant calendar.

## Package 4

Status: **not reproduced**. No Q096 fix commit is claimed. The Review row 127,
HTML reports, original SSE wire files and the linked
`continuation-600/Q096-error-evidence.json` establish one SQL read, local model
generation, no repair, then `stream_failed`/ParseError after the agent response
source event. They do not provide the historical bounded SQL, result projection
and exact stack needed to identify a parser operation. The request shape is an
email lookup for a named contact; only a synthetic contact name was replayed.
Current normal and SSE both stop that ambiguous form with clarify, 0 model and
0 SQL calls. This is **not** evidence that the historical post-SQL failure is fixed.

Separate synthetic controls (`test_sql_agent_response_processing_contract.py`):
an explicit-name contact list with synthetic email projection finishes in both
wrappers and commits context; an injected formatting ParseError after one SQL
read returns pipeline_failed and leaves history empty; an injected producer
exception emits SSE error with no done, ordinary HTTP 502, no leaked exception
text, and releases the run registration/stream lease. `package4-final-controls`:
3 methods/4 subtests, zero failures/errors/skips. These are generic controls,
not a historical regression. Initial control fixtures used an unsupported
natural email projection phrase and did not reach SQL; those failures are not
claimed as a Q096 reproduction. The generic fixture was corrected to an
already supported list request rather than expanding production scope.

Required follow-up evidence: sanitized exact historical generated/bounded SQL,
projection/result types and the stack identifying the failing parse call.

## Package 1 final review follow-up

Additional before/after evidence: `package1-review-red`, 9 methods/40 subtests,
5 assertion failures, zero errors. Explanatory «رمز عبور را توضیح بده» and
count-only secret metadata requests must not become disclosure intents. Model
clarification is now a controlled local message (or one of the existing fixed
safe clarification texts), never arbitrary model text. Explicit completion
claims are unsupported; unknown wording is converted to a controlled clarify.
The new test distinguishes these two valid non-success statuses rather than
assuming every wording has to use clarify. Grounded formatter output carries
its provenance so a valid multi-result record-state report is retained.
Output failures do not invent zero model/read counts in history.

After: `package1-review-green`, 46 methods/150 subtests across four suites,
zero failures/errors/skips. This is a package 1 follow-up, not a Q096 fix.

## Backlog outside the four fixes

The generic control preparation observed an active column with a digit in its
name (`EMailAddress1`) being reduced to `emailaddress` by residual numeric-token
stripping, then rejected as filter_unsupported in a named-contact projection.
The synthetic evidence is retained in package4-controls. No SQL ran; this is a
projection-recognition limitation, not evidence of wrong CRM data. No source,
column, relationship or parser exception was granted to make this control pass.

## Final offline verification and Git

Implementation commits:

| Package | Local commit |
|---|---|
| 1 | `52403aaaf316dfc03cb05f81c1b14e4465ba96a1` |
| 1 clarification/explanation follow-up | `53cde4618c774f4db38dd8b65842fe34dcbdc3d5` |
| 2 | `a2dd6a7b0535fcaae15545f2f269f57f29d3b649` |
| 3 | `6f41c0238ce4e360b654589a969f1df5d888e745` |
| 4 | None: historical failure not reproduced; no speculative production change |

Final command, after all production changes:

```powershell
C:/Python314/python.exe -I -S -B artifacts/sql-agent-stabilization-20261027/run_acceptance.py final-verified
```

Result: **30 commands, 316 unittest methods, 656 subtests; all exits 0,
zero failure/error/skip/expectedFailure**. Baseline was 26 commands, 288
methods, 552 subtests, all green. New tests contribute 28 methods/104 subtests.
Manual scripts in the reviewed command list are separate and not added to
unittest totals. Counters delegate to the original unittest result methods;
they do not replace assertions or turn failures into successes.

The reviewed whitelist (26 original commands plus four new suites) is the safe
offline suite, not unrestricted test discovery. Live DB/Dynamics/provider tests,
application startup, panel checks and the VM-only GLOBAL_SQL_ANALYTICS harness
were not executed. The latter still has APPROVED_VM_RUNTIME=None at line 51;
no VM approval/configuration or dependency install was invented. The runner
reuses the existing local reviewed command manifest under the supplied backup
reports and existing runtime/dependencies; missing prerequisites must stop it.
The original report/manifest runner was never executed in its source directory
or overwritten; all new logs are under this mission's artifacts directory.

Current integrity check: 55 previously existing owner files recorded at start;
54 remain byte-identical, and the handoff's original byte prefix has its exact
starting SHA256. Its authorized appendix is the only alteration among those
55. Initial index empty; every implementation commit left it empty. No owner
file was staged, no hook bypass, user identity/configuration edit or push.
The final documentation/shared-control commit is recorded after creation in
the handoff; no history amend is needed.

### Changed files

| File | Purpose |
|---|---|
| backend/app/sql_agent/readonly_policy.py | Local command/disclosure gate and controlled model clarification |
| backend/app/sql_agent/semantic_request.py | Required names/count/amount, original literals, structural date bounds |
| backend/app/sql_agent/agent.py | Direct-call gate, generation/repair contract, AST checks and formatter provenance |
| backend/app/core/text_normalization.py | Shared detection-only normalization without routing dependencies |
| backend/app/services/question_router.py | Reuse normalization; preserve date-list shape and list cap |
| backend/app/services/timefilter.py | Shared normalization and fail closed on unresolved selection times |
| backend/app/services/chat_service.py | Entry/output policies, refusal history and date non-execution |
| backend/test_sql_agent_stabilization_intents.py | Five refusal targets, read/explanation controls, output guard/parity/history |
| backend/test_sql_agent_stabilization_constraints.py | Three named-count targets, AST loss checks, concurrency, approved fixtures |
| backend/test_sql_agent_stabilization_dates.py | Q357 spellings, UTC fixture boundaries, model/repair and concurrent ranges |
| backend/test_sql_agent_response_processing_contract.py | Generic synthetic controls and explicitly non-reproduced Q096 diagnostic |
| artifacts/sql-agent-stabilization-20261027/run_acceptance.py | Reviewed guarded replay; isolated evidence output and real test counts |
| docs/CRM_GENERAL_SQL_AGENT.md | Current supported/blocked behavior and evidence boundaries |
| docs/AGENT_HANDOFF.md | Append-only execution/hashes/next-step record; owner-owned untracked file retained |
| docs/SQL_AGENT_STABILIZATION_20261027.md | Separately committable mission evidence, coverage and limitations |

### Acceptance target coverage

Q374/Q375/Q376/Q372/Q405: unsupported, equal normal/SSE text and history status,
0 SQL model and executor calls. Q027/Q362/Q363: explicit company scope is
unsupported in current configuration, ambiguous synthetic prefix/suffix names
clarify before generation; 0 model/executor calls. Q357: both spellings stop
before generation/execution under unconfirmed storage and preserve a list and
both boundaries in the approved offline fixture. Q096: **not reproduced**;
generic controls are not counted as a Q096 regression or fix.

Next: review packages 1–3 offline; obtain historical sanitized SQL/projection/
stack for Q096; separately decide/approve company relationships and date storage
before any future activation. Real-data or pilot readiness remains unverified.
