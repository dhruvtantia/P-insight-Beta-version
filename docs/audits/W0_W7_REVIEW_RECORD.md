# W0–W7 ordered code-review record

Started: 2026-12-11. Reviewer: Codex, at the owner's request.
Status: ordered code review complete; final R01 reader-graph hardening passes
focused checks and is undergoing combined revalidation. Published CI
and owner/independent acceptance are maintained in [review issue #59](https://github.com/dhruvtantia/P-insight-Beta-version/issues/59).
Review baseline: audit #60 `f26ff2a58423be3ae124f986d7989d040535b4d5`.
This records an agent code review and verification; owner merge authorization
and any required independent approval remain separate decisions.

Review the existing stack in order. For each confirmed new defect, reproduce it
before editing, retain a focused regression, check adjacent behavior, and record
the final disposition here and in GitHub. Followups are isolated above #60;
existing W4–W7 and audit heads are retained. Use synthetic inputs and disposable
proof databases, retaining the W1 and backup volumes. W8/W9 remain deferred.

| Order | Scope / reviewed source | Review state | Evidence and disposition |
| --- | --- | --- | --- |
| A | W0–W3 foundations; merged #48/#49/#53/#55 and current audit repairs | Reviewed | Runtime/configuration, identity, owner/source/revision boundaries inspected; 437 focused tests pass. Prior audit repairs remain required dependencies. |
| B | W4 #54 `efd8e99c7947d7867a51339037c49099f816d4a0` plus audit dependencies | R01 final graph hardening under combined verification | All 410 focused import tests pass; original bytes, receipts, retry/rollback and all five wrappers inspected. Earlier native evidence is retained below; the final native proof also matches the relocated table's actual mapping. |
| C | W5 #56 `ce3bed0ae1e559e100a5405e23ea1f5fb8092a6e` plus audit dependencies | Reviewed | Owner → portfolio → job → stage ordering, publication/lease fences, worker/IPC bounds, retry/cancel and history-run selection inspected; all 44 focused tests and the full 24-case process/crash matrix pass. |
| D | W6 #57 `c2355bbad168b9c40ae9f10f912e194669169232` plus audit dependencies | Reviewed with R02 repaired | 236 focused provider/import/job/read checks and 16 clean-source native PostgreSQL/API/worker checks pass, including original symbol identity through every stage. |
| E | W7 #58 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f` and audit #60 | Reviewed with R03 repaired | Decimal limits/allocation, source/projection integrity, bounded shared locks, provenance/tokens, nullable/exact API/UI consumers and audit A01–A09 inspected. All 129 focused tests and 15 native checks pass. |
| F | Combined stack and followups | Revalidating final R01 graph hardening | Previous complete gate passed 1,805 backend / 141 frontend / 82 native / 31 tooling checks. Final combined proof is being repeated; current source/CI/acceptance is recorded in GitHub. |

## Findings

All three new findings have reproducible failing-then-passing evidence and are
repaired. Additional targeted regressions supplement the previous audit.
The prior audit's A01–A09 remain recorded
in [W0_W7_FINDINGS.md](W0_W7_FINDINGS.md), and must be reviewed as dependencies
of the original stage drafts rather than silently treated as already merged.

### R01 — P1: worksheet relationships bypass raw-value preflight (W4)

An internal worksheet relationship can point outside `xl/worksheets/`, including
to a part whose extension is not `.xml`. The workbook reader follows that
relationship, while the old preflight identified worksheets only by filename.
`100.000000000000001` was therefore accepted as `100`; malformed worksheet roots
also reached the reader. Two precision regressions and one root regression
failed before the fix; a direct parse reproduced the changed source amount.

Preflight now resolves internal worksheet relationship targets before reading
worksheet parts, applies the same raw numeric/date/grid/formula checks regardless
of part path/extension, validates the worksheet root, and rejects missing or
out-of-package targets. Supported absolute and relative targets retain exact
values. Twenty-three focused cases cover ordinary values, precision, malformed roots
and reserved relationship-part aliases. The 396 adjacent import checks passed
before the two reserved-part additions. The W4 PostgreSQL proof additionally checks
both relocated paths across all five HTTP wrappers without database mutations.
The clean repair commit is `b2637b8`; all 19 native checks passed and its report
confirms unchanged tracked source and removed disposable database.
Review of the repair found an uppercase `.RELS` alias of the reserved part
extension. Its failing regression was fixed by a case-insensitive rejection;
105 workbook/archive/format regressions pass, and native coverage includes it.

Comparison with the pinned workbook reader then reproduced a mislabelled
relationship bypass: the reader follows a workbook sheet's relationship ID
without requiring its type label to be a worksheet. Final preflight therefore
validates workbook sheet IDs against unique, direct relationships and inspected
worksheet targets. Content-type declarations identify XML/workbook parts even
with nonstandard extensions, with explicit per-part overrides taking precedence.
Workbook/relationship roots and duplicate raw cell values also fail closed.
XLSX uses the pinned openpyxl reader explicitly instead of a second format guess.
The added failing cases now pass, along with all 410 focused import tests.
Native cases use the actual relocated table mapping so a mapping error cannot
mask a preflight failure, and include mislabelled sheets and non-XML workbooks.

### R02 — P1: accepted symbols fail observation persistence (W4/W6/W7)

W4 accepts canonical symbols containing `&`, including their BSE suffix, while
W6's observation ticker schema rejected that character. A successful preview
therefore led to a 500 and rolled-back confirmation, with or without a reported
price. The peer-list schema also disagreed about `&` and `_`. Four HTTP
acceptance cases and three peer cases failed before the repair.

Observation and peer identifiers now share a bounded 20-character alphabet that
includes supported ampersand, underscore and hyphen symbols, retaining the prior
legacy aliases. API/OpenAPI validation is aligned. Seventeen new cases exercise
preview → confirmation → observations/core reads, peer identity, invalid-symbol
refusal and all four durable stages in offline/synthetic modes. All 236 focused
provider/import/job/read regressions pass. The W6 native proof now also imports,
processes and reads these supported symbols.
The clean R02 repair is `f592f04`; all 16 native checks passed and its report
confirms unchanged tracked source, removed database and stopped API/workers.

### R03 — P2: synthetic fundamentals survive read opt-out (W7)

After a completed synthetic run, restarting outside test or disabling the
synthetic opt-in flag excludes prices and profile fallback, but the core still
reported synthetic fundamentals as available with 100% coverage. Both flag and
environment opt-out regressions failed before the fix. A separate in-memory
rehearsal reproduced unavailable valuation alongside available fundamentals.

Profile and fundamentals availability now share the same accepted-quality set;
synthetic values require the opted-in test profile. Stored observations remain
intact and no provider is called. Both new regressions and 129 adjacent checks
pass. The W7 native proof adds a development API over the same PostgreSQL data
and verifies consistent exclusion of synthetic prices, profiles and fundamentals.
The repair commit is `3ba3a07`; all 15 native checks passed with clean source and
database/process cleanup verified.

## Verification and GitHub record

Previous complete clean-source gate before final graph hardening:
`3ba3a07e99216bad428960612fc216ae20f0b1c6`, tree
`f7ab87baac6fa8ae8827e2e3e7be2bd3c16ec6e7`.

| Verification | Result |
| --- | --- |
| Backend/Ruff | 1,805 tests passed; 32 existing warnings retained |
| Native PostgreSQL/API/worker | 19 W4 + 24 W5 + 16 W6 + 15 W7 + eight audit = 82 passed |
| W1/W2 | Startup, seed idempotence, database/worker restart, outage/recovery and two-owner identity checks passed; existing volumes retained |
| Concurrent identity | 300 ownership checks and 32 repeat-safe account requests passed |
| Frontend | All 141 tests, zero-warning lint, production build, type checking, generated contracts and dependency advisory gate passed |
| Root tooling/security | All 31 tests and the pinned committed-history secret scan passed; zero secret findings |
| Source/cleanup | All five native reports match the tested commit/tree, clean tracked source before/after and successful disposable database/process cleanup |

Final documentation changes do not alter the tested implementation. GitHub
repeats the full gate against the published head, including Linux resource
limits, fresh PostgreSQL migration/startup, isolated dependencies and policy
checks. Final CI/artifact links are maintained in issue #59 and the followup PR.

Foundation review A is recorded in issue #59. The ordered COMMENT reviews are
[W4](https://github.com/dhruvtantia/P-insight-Beta-version/pull/54#pullrequestreview-6300441175),
[W5](https://github.com/dhruvtantia/P-insight-Beta-version/pull/56#pullrequestreview-6300442116),
[W6](https://github.com/dhruvtantia/P-insight-Beta-version/pull/57#pullrequestreview-6300443187),
[W7](https://github.com/dhruvtantia/P-insight-Beta-version/pull/58#pullrequestreview-6300444282)
and [audit #60](https://github.com/dhruvtantia/P-insight-Beta-version/pull/60#pullrequestreview-6300445451).
They record agent code review, not an independent person's approval.

## Attachment checklist before W8

1. Confirm the original stage/audit SHAs and the latest verified followup head.
   The original drafts are not independently complete without the audit and
   review repairs; accept the full reviewed dependency set.
2. Obtain explicit owner merge authorization and any required independent
   approval. Code-review COMMENT records do not supply either.
3. Follow W4 #54 → W5 #56 → W6 #57 → W7 #58 → audit #60 → review followups.
   Retarget each descendant to the intended integration branch after its parent
   is merged, and resolve/reverify any changed source. Preserve existing refs.
4. Require CI evidence for the actual resulting head/merge tree after retarget
   or reconciliation. Earlier-base workflow links are historical evidence.
5. After all authorized attachments, run the complete audit gate on the final
   integration source and verify generated contracts, runtime/identity, source
   cleanliness and cleanup again. Only then begin W8's browser/session journeys.
6. Keep W9 fulfillment/release, provider rights, India-only hosted operations
   and independent/admin controls visible as their existing separate gates.
