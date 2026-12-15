# P-Insight: Execution Checkpoint

Updated 2026-12-15. [Operating plan](EXECUTION_PLAN.md) | [Release decisions and gates](PRODUCTION_READINESS.md).

## Current product priority

The owner reviewed the packaged app and reported file import failures and
missing features. Personal acceptance remains open. The next work is the
[broker connection and portfolio import plan](BROKER_IMPORT_PLAN.md).
Prove one authorized account from sign-in through a reconciled dashboard
before expanding to additional Indian brokers. Upload improvements and
other feature work are deferred. No live connection has been verified.
The local synthetic profile and India-only data decision remain in force.

Zerodha is first. [Start the separate preview](ZERODHA_PREVIEW.md) with
`./scripts/zerodha`. Steps 1–4 support a fictional walkthrough, including
confirmed saving and manual syncing in local SQLite. The private connector
remains memory-only. Owner eligibility, India-only processing and a real
comparison remain unverified. Dashboard integration is step 5.

## Current workable-core checkpoint

W0–W8 and all reviewed audit/followup repairs are merged. Current main is W8
merge `c2a31dfea46775474bf8961a9858988adb4d4b03`, tree
`490ac44a769ee093077b16eff09b38cc2c33e5e7`. Reviewed CI #134 and merged CI #135
passed; the local merged regression passed 1,832 backend, 161 frontend,
83 PostgreSQL, 18 browser and 31 tooling tests. The ordered earlier attachments
remain in [record #59](https://github.com/dhruvtantia/P-insight-Beta-version/issues/59).

W9 local account fulfillment and release rehearsal are implemented in
[draft PR #63](https://github.com/dhruvtantia/P-insight-Beta-version/pull/63).
The original complete local core gate and final documentation-head CI #141
passed 1,857 backend, 164 frontend, 96 PostgreSQL, 19 browser and 31 tooling
tests. The [W9 review](audits/W9_REVIEW_RECORD.md) adds regressions and repairs
for subject-lock budgets and retention/retry contention; the PR owns current
exact-head verification of those corrections. W9 remains unmerged and owner
acceptance is not implied. See [launch readiness](LAUNCH_READINESS_2026_12_12.md)
for local testing and the remaining hosted/provider/customer gates.
The B/C delivery entries below are historical evidence, not the current next-action queue.

## Current Release Direction

**Local-first direction (2026-12-12)** — finish a dependable local application,
test/use it personally through the appropriate data profile, and defer hosted
vendor selection/setup to minimize recurring costs before income. The earlier
US$120–150 scenario is not a current spending commitment. The
[local-first acceptance plan](LOCAL_FIRST_PERSONAL_ACCEPTANCE.md) records the
testing and cost boundaries. The broker plan above sets the next work order.

The retained release ordering is **working core first, unfinished modules later**
(2026-10-27). [CORE_RELEASE.md](CORE_RELEASE.md) defines private R1, explicit
deferrals and C0-C6 acceptance. The older full-roadmap-before-first-launch
decision below is historical, superseded for ordering. No public deployment,
paid account, vendor purchase or real-data use is approved.

The owner confirmed an initial US$120-150/month planning envelope and professional
UI quality on 2026-10-28, then required portfolio data to stay in India.
[The residency boundary](DATA_RESIDENCY.md) supersedes the Render/Singapore
candidate. Country and budget are confirmed; the actual eligible India-region
services, total bill and operational proof remain open. No purchase or real-data
release follows from these decisions.

C0 delivered the reviewed scope and unapplied bootstrap template in PR #27. C1 private,
synthetic-only hosting preparation can overlap C2 identity/contracts; applicable
security/delivery/license/data gates still apply before affected use. Do not
wait for every optional module before building the core journey.

## Accepted Baseline

B00 was reviewed and accepted through [PR #3](https://github.com/dhruvtantia/P-insight-Beta-version/pull/3), merged at `9b71c53953373421bbc360244b794d8a78edc435`.

- 91 backend tests passed during final local review; Ruff and diff checks passed.
- [Exact-head CI](https://github.com/dhruvtantia/P-insight-Beta-version/actions/runs/39319125469) passed backend checks/PostgreSQL migrations and frontend build/type checking.
- [Post-merge CI](https://github.com/dhruvtantia/P-insight-Beta-version/actions/runs/39335580474) passed both jobs.
- Local main and the prior development baseline were reconciled to the accepted merge without discarding working source, unrelated local evidence or the existing locked linked worktree.

This records accepted development evidence, not production certification. The SHA is a historical acceptance anchor; always verify live GitHub/local state before starting work.

## Current Delivery Record

**B01 accepted:** [issue #4](https://github.com/dhruvtantia/P-insight-Beta-version/issues/4), [PR #11](https://github.com/dhruvtantia/P-insight-Beta-version/pull/11), merged at historical anchor `ab06e960df7ca9a6c69851e32493626df4961636`. Exact-head and post-merge CI passed, and local main/development baseline were safely reconciled. The issue owns detailed acceptance evidence.

**Historical scope decision:** on 2026-10-19 the owner answered **"Full roadmap required at launch"**. [Decision #12](https://github.com/dhruvtantia/P-insight-Beta-version/issues/12) preserves that accepted documentation evidence. The 2026-10-27 core-first decision above now supersedes release ordering; the full roadmap remains retained. B01 stays accepted.

**B02 accepted:** [issue #5](https://github.com/dhruvtantia/P-insight-Beta-version/issues/5), [PR #14](https://github.com/dhruvtantia/P-insight-Beta-version/pull/14), historical merge anchor `8863888276d3e399c0933d3f08d0afc68b7a5673`. Exact-head and post-merge CI passed and local baselines were safely reconciled. Both progress routes pass explicit owner context into the shared status service before reading details; public response shapes are unchanged and unexpected errors are sanitized. The issue owns detailed evidence.

B02 historical isolated-source verification: 29 new synthetic access-contract cases; 50 focused upload/access/auth tests and all 120 backend tests passed. Ruff and diff checks passed. This evidence does not substitute for live service checks or the remaining security batches.

**B03 accepted:** [issue #6](https://github.com/dhruvtantia/P-insight-Beta-version/issues/6), [PR #15](https://github.com/dhruvtantia/P-insight-Beta-version/pull/15), historical merge anchor `ff3f27b2759c6a1d686c4693ee1d6ff560d7c29e`. Exact-head/post-merge CI passed and local baselines were safely reconciled. All three supported creation routes pass authenticated identity; the shared save boundary refuses missing owners when authentication is enabled. [Compatibility policy](UPLOAD_COMPATIBILITY.md) records retained contracts and limits. The issue owns detailed evidence.

B03 historical isolated-source verification: 38 new synthetic ownership cases and all 158 backend tests passed. This covers sequential database ownership/activation, not private files, concurrent constraints or durable enrichment. Explicit auth-disabled local behavior remains, not production approval.

**B04 accepted:** [issue #7](https://github.com/dhruvtantia/P-insight-Beta-version/issues/7), [PR #16](https://github.com/dhruvtantia/P-insight-Beta-version/pull/16), historical merge anchor `cfee8046532f925ed67b646e33274d733564b26e`. Exact-head/post-merge CI passed and local baselines were safely reconciled. Private optimizer/quant results use explicit owner/portfolio scope, current holding/history/benchmark inputs and calculation settings. Mutation generations fence cache publication; failures bypass storage. See the [cache contract and remaining revision gates](COMPUTATION_CACHE_CONTRACT.md). The issue owns detailed final evidence.

B04 isolated-source verification: 73 new cache/provider/HTTP cases and all 231 backend tests passed; Ruff passed. Full runtime OpenAPI is unchanged, and real optimizer/quant outputs match the accepted baseline on a fixed synthetic dataset (excluding the computation timestamp). Baseline health/readiness, unauthenticated rejection, fresh SQLite migrations and frontend type-checking passed. These do not establish production availability or general financial correctness. The revision token is an interim timestamp surrogate, not B09's required persisted revision; distributed revision/job correctness remains open.

**B05 first slice accepted:** [issue #8](https://github.com/dhruvtantia/P-insight-Beta-version/issues/8), [PR #17](https://github.com/dhruvtantia/P-insight-Beta-version/pull/17), historical merge anchor `7c7fc118d39f025518b4f24e3a78752d4c8b864a`. Exact-head/post-merge CI, including managed PostgreSQL staging startup and frontend build/type-check, passed. Local baselines were reconciled with local evidence and the locked worktree preserved. Validated settings reject incompatible staging/production configuration; managed startup checks migration stamps read-only, while disposable SQLite bootstrap requires explicit opt-in. Public health is minimal, diagnostics are local-only, and generic transport/JWT/readiness failures are sanitized. The frontend diagnostic consumer is updated. See the [runtime safety contract](RUNTIME_SAFETY.md).

**B05 second slice and whole-batch acceptance:** issue #8 owns the current delivery status, reviewed PR, exact-head/post-merge checks and reconciliation evidence. Shared approved messages cover reviewed embedded provider/job/parser error boundaries, including read-time filtering of old saved failure reasons without rewriting customer data. Column mapping has one strict structural parser across both confirms and refresh; wrong-shaped JSON becomes 422. A broker-reported sync error stops before holdings replacement. B02/B03 ownership and B04 numerical/cache behavior remain regression gates, not assumed consequences of these edits.

B05 second-slice historical evidence: 78 new synthetic failure-injection cases and all 401 backend tests passed. Runtime schema kept operation shapes/components except a corrected broker-sync description; optimizer/quant outputs matched the accepted synthetic baseline excluding timestamp. Issue #8 owns acceptance. These were safety/parity checks, not general financial or production certification. Full-product B25-before-B24 and modular ownership remain; current R1 ordering is defined above.

**B05 final delivery verified:** [PR #18](https://github.com/dhruvtantia/P-insight-Beta-version/pull/18), historical merge anchor `47867961bf56072f7dae9939614302e030d638aa`. Exact-head/post-merge checks passed, local baselines were safely reconciled, and issue #8 is closed as completed. B05 needs no repeated implementation.

**B06 first slice:** issue #9 owns current review/delivery. The [build contract](BUILD_DELIVERY.md) aligns exact runtime versions, frozen pnpm installation and pinned backend test tools, with regression checks. This slice does not close B06: backend lock consolidation/integrity, advisory/license/secret policy, actual GitHub enforcement and separate runtime-artifact review remain. Main was observed unprotected on 2026-10-20; no protection change or production deployment is implied.

**B06 first-slice delivery verified:** [PR #19](https://github.com/dhruvtantia/P-insight-Beta-version/pull/19), historical merge anchor `638c4802194e47351254a19bb8741b5c5b47b619`. Final-head/post-merge checks passed with 405 backend tests, frontend build/type checks and PostgreSQL startup. Local baselines were safely reconciled. Issue #9 remains open; owner-approved required CI without self-approval still needs administration access and effective-rule verification.

**B06 backend dependency slice:** issue #9 owns accepted evidence. The [dependency policy](DEPENDENCY_POLICY.md) defines one Poetry graph with separate hashed app/dev/bootstrap/maintenance exports, fail-closed checks and dated scan limits. Numerical packages are retained; framework/security updates include reviewed OpenAPI metadata differences. This does not certify financial correctness or complete B08 reconciliation. The current core-first queue, not this historical slice's former next-action order, governs new work.

**B06 backend slice accepted:** [PR #20](https://github.com/dhruvtantia/P-insight-Beta-version/pull/20), historical merge anchor `996327043043018593302e0f102d03ed7b70c8c7`. Exact-head/post-merge Linux checks passed, including all 418 tests, isolated runtime/dev/maintenance installs, backend advisory/export checks and PostgreSQL startup. Local baselines were reconciled with all preserved evidence/worktree entries unchanged. Issue #9 owns full delivery evidence; the old local Python environment was not upgraded.

**B06 frontend dependency slice accepted:** [PR #21](https://github.com/dhruvtantia/P-insight-Beta-version/pull/21), merge `65e23b007ecea44d49d9e7b9bb1132025fb3ca25`. Exact-head and post-merge checks passed; the post-merge frontend registry timeout passed on a same-source retry without policy changes. All 419 backend tests and 70 direct frontend checks passed; local source was preservation-checked and reconciled. The owner-approved exact-backport rule retains one visible `verified-local-backport` version finding, not a clean raw scan. Its [review](DEPENDENCY_POLICY.md#approved-verified-fix-rule) was re-reviewed on 2026-12-03 client time and expires 2026-12-16 00:00 America/Toronto; no automatic renewal. Issue #9 owns full evidence. No whole-B06 acceptance or deployment is implied.

**B06 secret-control/runtime-review slice accepted:** [PR #22](https://github.com/dhruvtantia/P-insight-Beta-version/pull/22), merge `1370723bcfdb72cb779ee90922ae94959bedb415`. Exact-head and post-merge checks passed, including 420 backend tests, 17 secret-scanner tests, 70 frontend checks and PostgreSQL startup. GitHub's delayed aggregate/run registration was resolved without bypass. Local source was preservation-checked and reconciled; existing files/installations and locked worktree are unchanged. The [tracked-runtime review](TRACKED_RUNTIME_REVIEW.md) preserves the directory and history; no cleanup is authorized. Issue #9 owns evidence; license approval and owner-admin GitHub enforcement remain.

**B06 license-inventory slice accepted:** [PR #23](https://github.com/dhruvtantia/P-insight-Beta-version/pull/23), merge `a9c1f0199dbc83a3598d5acb55d9edacb78c0607`. Exact-head CI 39946621303 and post-merge CI 39961050295 passed; report artifacts were downloaded/verified and local baselines preservation-checked and reconciled. [Validated inventories](LICENSE_REVIEW.md) establish environment/lock coverage, not license compatibility: every record remains review-required. Artifact texts/notices/license choices and owner-admin enforcement still block whole B06. Issue #9 owns full delivery evidence; do not repeat this accepted tooling slice.

**B06 frontend-lint slice accepted:** [PR #24](https://github.com/dhruvtantia/P-insight-Beta-version/pull/24), merge `9f1e60dca613c8e5629dd53ab504f426bc77f993`. Exact-head CI 40543279433 and post-merge CI 40576176454 passed: 423 backend tests, 31 root tooling checks, 104 frontend checks, lint/build/types and PostgreSQL startup. Real React/Chrome merged-source tooltip regression and preservation-checked local reconciliation passed. Five visible warnings remain; this is not whole-B06 acceptance or deployment. Issue #9 owns evidence.

**B06 first artifact-evidence draft:** [PR #25](https://github.com/dhruvtantia/P-insight-Beta-version/pull/25) remains separate/unmerged at `a8dd920f055deb80a7a133e16d22c6e1b842d34e`. Its old-base checks do not prove current-main integration; reconcile/review/retest before separately authorized delivery. Evidence is not license approval or a complete notice bundle.

## Near-Term Queue

**C0 accepted:** [PR #27](https://github.com/dhruvtantia/P-insight-Beta-version/pull/27),
merge `cf9868fdd06e92bffb754041f72cc0de30d6935d`, passed exact-head and fresh
post-merge CI 40628907610. Local main/development were safely reconciled with
local evidence, installations and the locked worktree preserved. Issue #26 owns
live acceptance. No account, paid service, deployment or functional hosted core
was created. New hosting projects are needed; the subsequent budget/India-only
decision above governs their provider/profile review.

**C2/B07 token slice accepted:** [PR #28](https://github.com/dhruvtantia/P-insight-Beta-version/pull/28),
merge `f8efc9e2b6b33f6131b321157136dcb03a872a7e`; exact-head CI 40630391360 and
post-merge CI 40630963515 passed, including 639 backend tests/19 retained warnings,
frontend checks and PostgreSQL startup. Local main/development were safely
reconciled with evidence/installations/locked worktree preserved. See the
[token contract](AUTH_IDENTITY.md) and issue #10 for accepted slice evidence.
The shared verifier now requires the configured issuer/audience, end-user role
and complete valid lifetime/identity claims before local identity resolution.
Bounded JWKS cache/timeout/rotation and synthetic malformed-token/key tests are
part of this slice. This is not whole-B07 acceptance: concurrent provisioning,
the complete access/session matrix and applicable PostgreSQL/external account
evidence remain. Hosted identity-vendor residency is not accepted merely because
its synthetic JWT checks pass.

| Order | Batch / delivery issue | Acceptance focus |
|---|---|---|
| 1 | C1 [core release](CORE_RELEASE.md) | India-only data-flow/provider evidence, complete quote within the approved envelope, account/access/runtime fit; no Render application |
| 2 | C2 / [B07 identity](https://github.com/dhruvtantia/P-insight-Beta-version/issues/10) | Token slice accepted; next concurrent provisioning and complete owner/session matrix, then API/revision contracts |
| Parallel | [B06 controls](https://github.com/dhruvtantia/P-insight-Beta-version/issues/9) | Artifact/notices/choices and owner-admin enforcement remain gates for affected use/release, not falsely completed |

Issues contain desired acceptance, not proof of completion. Do not infer that an open issue was tested or fixed. Later B08-B25 batches are defined in the operating plan and receive delivery issues as they approach execution.

## Milestone Evidence

| Milestone | Current evidence / gate |
|---|---|
| M0 baseline/tracking | B00 accepted; B01 publication acceptance is recorded in issue #4 |
| M1 safe foundation | B02-B05 accepted; B06/B07 remain. These bounded slices do not establish full private-operation isolation |
| M2 data contracts | B08/B09 ownership/revision/API/database gates remain |
| M3 import/enrichment | B10-B14 durable lifecycle and recovery gates remain |
| M4 financial correctness | B15-B17 provider/quality/numerical acceptance remains |
| M5 browser experience | B18-B20 session, UI and integration acceptance remains |
| M6 operations | B21-B23 deploy/email/alerts/restore/customer/capacity gates remain |
| M7 full-roadmap launch | B25 required-feature acceptance must precede B24 full-product rehearsal and launch decision; both remain |

## Scope and Open Decisions

| Decision | State | Before it is needed |
|---|---|---|
| First usable release | APPROVED: private core first; deferrals in CORE_RELEASE; older decision #12 historical | R1 C0-C5 acceptance; full roadmap retained for later, not counted implemented |
| Markets/assets/currencies and real-time/advanced specifications | OPEN; includes defining README US expansion and real-time analytics promises | Instrument/feed/methodology contracts and full-scope estimate |
| AI/news/events/billing/brokers/screener implementation choices | OPEN; inclusion is required, provider/pricing/permissions details are not selected | Affected specification, integration or purchase |
| Budget and portfolio-data country | APPROVED: initial US$120-150/month envelope; portfolio data stays in India | Itemized India-profile cost and full data-flow evidence still required before provisioning |
| Data contracts/rights and eligible services | OPEN; do not infer eligibility from a Mumbai selector | Affected data/vendor/hosting commitment |
| Retention, export/delete, support and disclosures | OPEN | Customer lifecycle and release acceptance |
| Required-check/review enforcement and deployment linkage | VERIFY in B06/B21 | Relying on server enforcement or production promotion |

Open specification and commercial decisions do not prevent the next code-only safety batch. Required features with unresolved specifications remain launch blockers, not exclusions. Scope approval is not vendor-purchase or go-live approval. Re-estimate the full roadmap after specification and provider eligibility; do not reuse a beta-only delivery estimate.

## Delivery Evidence Required Each Time

Record in the linked issue: selected batch/slice; allowed ownership surface; actual base/head; tests and environment; review findings; PR URL and exact-head checks; final merge/post-merge checks; safe local reconciliation; remaining dependencies; next action. Sanitize all public evidence.

GitHub Issues own live delivery state. The checkpoint owns the durable navigation and accepted evidence anchors. A merged PR is not a production deployment, and CODEOWNERS is not proof that branch protection is configured.

## Historical B/C Next-Session Note

The current checkpoint is W9 review and a launch-readiness stocktake. The older
queue below is historical context and does not restart accepted W-stage work.

Read CORE_RELEASE, DATA_RESIDENCY and live delivery issues, then verify GitHub/local main and open drafts. PR #28's token slice and PR #27/C0 are accepted; do not repeat them. Next code is concurrent provisioning/private access, then API/revisions. Prepare an India-only service/data-flow/cost review for C1; do not apply the older Render template or assume a Mumbai database proves residency. B06 license/notices/choices and owner-admin enforcement remain gates for affected use/release. PR #25 needs current-main integration and separate delivery. Exact-backport review expires 2026-12-16 without automatic renewal. Preserve local evidence/installations/locked worktree; do not publish private findings or delete tracked runtime. Revisit B04 revision fencing when B09 lands.
