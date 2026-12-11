# W0–W7 integration audit and review plan

Status: COMPLETE for stocktake, repairs and full local regression. Final-head CI
and human review state are maintained on the audit draft linked from
[review issue #59](https://github.com/dhruvtantia/P-insight-Beta-version/issues/59).
The subsequent requested ordered code reviews are complete; see the
[review record and attachment checklist](W0_W7_REVIEW_RECORD.md).
Baseline: W7 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f`, tree
`636020d2d7e29ab3aef798b8b4167d47eb81dc22`.
Previous verification: CI #117, 1,760 backend tests, 139 frontend checks and
71 W4–W7 PostgreSQL acceptance checks. Those are historical baseline results;
this audit will record its own source and verification evidence.

## Objective and boundaries

Before W8/W9, take stock of every W0–W7 boundary, reproduce defects and fix them
in small, reviewable steps. Check both implementation and agreements between
modules, including mismatched status/documentation. Keep original source bytes,
accepted revisions, existing data, stage branches and draft PRs intact. Use
synthetic inputs and disposable proof databases; retain the existing W1 volume.
Do not implement W8/W9 journeys, merge, deploy, purchase services or enable feeds.

## Execution sequence

| Pass | Scope and checks | Required output |
| --- | --- | --- |
| 1. Baseline and inventory | Local/remote refs, PR bases/reviews/CI; stage requirements versus current status; reproducible commands, settings, migrations and generated files | W0–W7 stocktake with implemented, verified, review-pending and deferred states distinguished |
| 2. Identity and revision boundaries | W2 identity, disabled/logout sessions and guessed IDs; W3 portfolio/source/revision ownership; current-only reads, cache identity, accepted metadata, refresh/delete/activation lock order | Concrete reproductions and focused ownership/concurrency tests for discovered gaps |
| 3. Import and persistence | W4 parser/preview/confirm parity, compatibility routes, bounded errors and ingress, original bytes, duplicate/lost acknowledgement, atomic rollback and deletion | Confirmed fixes preserving immutable inputs and earlier import contracts |
| 4. Jobs and observations | W5 dispatch/claim/heartbeat/recovery/cancel/retry/supersession and publication fences; W6 timeouts, closed observations, stale/missing/unsupported states, latest-run selection | Failure and restart checks, no stale publication or invented values |
| 5. Read/API/frontend integration | W7 decimal ledger, exact fields, allocation, provenance and token consistency; adjacent consumers, nullable totals, legacy compatibility, feature boundaries and generated types | API and UI contract fixes with numerical/response evidence; W8 work stays deferred |
| 6. Verification and GitHub handoff | Full backend/Ruff, W1 runtime/W2 identity, W4–W7 PostgreSQL proofs, frontend checks/build/types/lint, current CI/security/dependency gates, sanitized reports | Final findings register, clean tested commit/tree, draft audit PR and actionable GitHub review sequence |

For every confirmed defect: record the failing invariant and affected stages;
reproduce it before editing; make the smallest boundary fix; run focused checks
plus adjacent regressions; inspect the diff; record the result. Related fixes
may share a commit, but unrelated failures must remain separately traceable.
Do not weaken tests or change the financial/input contract merely to obtain a
green result. Record actual blockers and complete unaffected audit work.

## Review sessions to prepare

These are ordered review agendas, not scheduled appointments. Dates, attendees
and calendar invitations are not assumed.

| Session | Suggested length | Material | Decision/checklist |
| --- | --- | --- | --- |
| A. Foundation and audit scope | 45 minutes | W0–W3 merged evidence, inventory, current audit findings | Agree on supported local scope, identity/source invariants and outstanding acceptance limits |
| B. Import contract | 60 minutes | W4 PR #54, parser/transaction evidence, relevant audit fixes | Review golden/malformed files, original bytes, ownership, concurrency, rollback and repeat-safe imports |
| C. Durable work | 60 minutes | W5 PR #56 and relevant audit fixes | Review state transitions, lease/lock ordering, crash matrix, cancellation, retry and supersession |
| D. Provider quality | 45 minutes | W6 PR #57 and relevant audit fixes | Review units, currency, timestamps, budgets, quality states and disabled external-feed boundary |
| E. Read model and integration | 60 minutes | W7 PR #58, audit PR and final regression matrix | Review decimal examples, partial totals, provenance, cross-endpoint consistency and remaining findings |
| F. Attachment readiness | 30 minutes | Review outcomes and latest CI for the whole stack | Resolve blocking findings; explicitly approve any merge sequence; require post-merge verification before W8 |

W4 → W5 → W6 → W7 → audit is the proposed dependency order. Revalidate and
retarget descendants after each authorized merge; do not merge the stack merely
because aggregate CI is green. A review session completes only when findings,
decisions, follow-ups and evidence are recorded in GitHub. Existing drafts remain
drafts until their review requirements are met. This audit will reconcile the
execution tracker and module issue status without claiming reviewed acceptance.

## Completion evidence

The plan was committed first in `51362cf`. Repairs and regressions are in
`30f27530bad7b81c55bddf69c7f4b1e25f1441f1`, tree
`1194341c1113355b37abd5d405e4abd3384c41a6`. The clean-source audit gate passed:
1,775 backend tests, W1 runtime/outage/restart, W2 identity and 79 native
PostgreSQL checks. All 141 frontend and 31 root tooling tests, lint, generated
contracts, type checking, production build and committed-history secret scan
passed. Concurrent identity sanity passed 300 ownership checks and 32
repeat-safe requests. The findings register records all nine dispositions.
W8/W9 and human review/merge acceptance remain separate.

Maintain a findings register alongside this plan, with severity, invariant,
reproduction, fix commit, focused check, regression check and disposition. The
final report must distinguish fixed findings, existing warnings, explicit W8/W9
deferrals and unresolved blockers. Attach only sanitized reports to GitHub and
keep private source bytes, raw provider payloads and local credentials out of
logs and artifacts.
