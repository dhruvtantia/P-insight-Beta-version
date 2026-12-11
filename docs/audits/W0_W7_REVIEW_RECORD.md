# W0–W7 ordered code-review record

Started: 2026-12-11. Reviewer: Codex, at the owner's request.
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
| B | W4 #54 `efd8e99c7947d7867a51339037c49099f816d4a0` plus audit dependencies | Reviewed with R01 repaired | 396 focused tests and 19 clean-source PostgreSQL/API checks pass; original bytes, receipts, retry/rollback and all five HTTP wrappers checked. |
| C | W5 #56 `ce3bed0ae1e559e100a5405e23ea1f5fb8092a6e` plus audit dependencies | Reviewed | Owner → portfolio → job → stage ordering, publication/lease fences, worker/IPC bounds, retry/cancel and history-run selection inspected; all 44 focused tests pass. Full crash matrix remains a final-stack regression requirement. |
| D | W6 #57 `c2355bbad168b9c40ae9f10f912e194669169232` plus audit dependencies | Reviewed with R02 repaired | 236 focused provider/import/job/read checks and 16 clean-source native PostgreSQL/API/worker checks pass, including original symbol identity through every stage. |
| E | W7 #58 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f` and audit #60 | R03 repaired; native proof pending | Decimal limits/allocation, source/projection integrity, bounded shared locks, provenance/tokens, nullable/exact API/UI consumers and audit A01–A09 inspected. All 129 focused read/provider/audit/feature checks pass. |
| F | Combined stack and followups | Pending | All findings resolved; complete regression, final-source CI/reports and attachment checklist |

## Findings

New findings will include priority, trigger, invariant, regression evidence,
repair and affected review sessions. The prior audit's A01–A09 remain recorded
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
values. Eleven focused cases cover ordinary values, precision, malformed roots
and reserved relationship-part aliases;
all 396 adjacent import checks pass. The W4 PostgreSQL proof additionally checks
both relocated paths across all five HTTP wrappers without database mutations.
The clean repair commit is `b2637b8`; all 19 native checks passed and its report
confirms unchanged tracked source and removed disposable database.
Review of the repair found an uppercase `.RELS` alias of the reserved part
extension. Its failing regression was fixed by a case-insensitive rejection;
105 workbook/archive/format regressions pass, and native coverage includes it.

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

After a completed synthetic run, switching to offline/development or disabling
the synthetic flag excludes prices and profile fallback, but the core still
reported synthetic fundamentals as available with 100% coverage. Both flag and
environment opt-out regressions failed before the fix. A separate in-memory
rehearsal reproduced unavailable valuation alongside available fundamentals.

Profile and fundamentals availability now share the same accepted-quality set;
synthetic values require the opted-in test profile. Stored observations remain
intact and no provider is called. Both new regressions and 129 adjacent checks
pass. The W7 native proof adds a development API over the same PostgreSQL data
and verifies consistent exclusion of synthetic prices, profiles and fundamentals.

## Verification and GitHub record

Record actual focused and full check outcomes, tested source identity and report
cleanup evidence before completing the review handoff. Check the entire
base-to-head diff, including newly added files. GitHub issue #59 owns review
outcomes and the proposed attachment order. A recorded code-review outcome
does not represent a scheduled meeting or a fabricated independent approval.
