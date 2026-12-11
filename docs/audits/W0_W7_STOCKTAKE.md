# W0–W7 current stocktake and review handoff

Recorded against W7 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f` and the separate
W0–W7 audit branch. [Audit plan](W0_W7_AUDIT_PLAN.md) |
[Findings and repairs](W0_W7_FINDINGS.md). Full local audit verification passed;
final-head CI and review records are linked from
[issue #59](https://github.com/dhruvtantia/P-insight-Beta-version/issues/59).

## Ordered review update — 2026-12-11

The requested agent code reviews were completed in order across foundations,
W4, W5, W6, W7 and audit #60. Three new findings are repaired: relationship-located
XLSX worksheets bypassing preflight, accepted ampersand symbols failing
observation persistence, and synthetic fundamentals remaining available after
opt-out. The [review record](W0_W7_REVIEW_RECORD.md) contains reproductions,
repairs, review links and the attachment checklist.

The combined clean-source gate at `3ba3a07e99216bad428960612fc216ae20f0b1c6`
passed 1,805 backend tests, 141 frontend tests, 82 native PostgreSQL checks and
31 root tooling tests, plus runtime/identity stress checks. All native reports
confirm source identity, unchanged tracked source and cleanup. Original stage
and audit heads remain preserved; the reviewed result includes audit #60 and
the separate review followups. Owner merge authorization and any required
independent approval remain pending. Current published CI is linked in #59.

## What is implemented and where it stands

CI verification is implementation evidence, not reviewed merge or release
acceptance. W0–W3 are merged foundations; W4–W7 are implemented, CI-verified
drafts with agent review complete. The audit and review repairs are additional
required dependencies. Counts below describe original stage proofs; the current
combined review totals are above.

| Stage | Modules | Implemented boundary | GitHub/evidence | Review state |
| --- | --- | --- | --- | --- |
| W0 | M0 | Versioned contracts, pinned toolchains, redacted acceptance reports, CI and module tracking | [PR #48](https://github.com/dhruvtantia/P-insight-Beta-version/pull/48); current audit reconciles stale tracking | Merged foundation; review current stocktake |
| W1 | M1 | Isolated PostgreSQL/API/worker, local-only identity environment, guarded seed/reset, readiness and restart/outage rehearsal | PR #48, `docs/W1_LOCAL_RUNTIME.md`, `scripts/local_runtime.py` | Merged foundation; no hosted-service acceptance |
| W2 | M2 | JWT/local identity boundary, race-safe provisioning, owner isolation, current-token rejection and durable account-action requests | [PR #49](https://github.com/dhruvtantia/P-insight-Beta-version/pull/49), `scripts/check_local_identity.py` | Merged; provider-session sign-out and request fulfillment remain W8/W9 |
| W3 | M3/M4 | Owned portfolio lifecycle, private original bytes, immutable accepted revisions, projection checks and revision-aware cache identity | [PR #53](https://github.com/dhruvtantia/P-insight-Beta-version/pull/53), [PR #55](https://github.com/dhruvtantia/P-insight-Beta-version/pull/55) | Merged; audit repairs lifecycle/metadata edge cases |
| W4 | M5 | One bounded CSV/XLSX command across wrappers, preview/confirm parity, source digest and idempotency, atomic source/revision/receipt | [Draft #54](https://github.com/dhruvtantia/P-insight-Beta-version/pull/54), 18 original PostgreSQL checks | Agent review complete; R01/audit dependencies required; owner acceptance and merge pending |
| W5 | M6/M7 | Transactional job/outbox, independent bounded worker, four stages, heartbeat/lease/retry/cancel/supersession and fenced effects | [Draft #56](https://github.com/dhruvtantia/P-insight-Beta-version/pull/56), 24 PostgreSQL crash checks | Agent review complete; audit dependencies required; owner acceptance and merge pending |
| W6 | M8 | Six normalized provider capabilities, explicit units/time/source/quality, request budgets, current-run observations, offline/synthetic-only operation | [Draft #57](https://github.com/dhruvtantia/P-insight-Beta-version/pull/57), 15 original PostgreSQL checks | Agent review complete; R02/audit dependencies required; owner acceptance and merge pending |
| W7 | M9 | Owned accepted-position decimal ledger, partial coverage, exact totals/returns, stable allocation, provenance and pinned coherent reads | [Draft #58](https://github.com/dhruvtantia/P-insight-Beta-version/pull/58), 14 original PostgreSQL checks, CI #117 | Agent review complete; R03/audit dependencies required; owner acceptance and merge pending |

W0/W1 merge: `d47d386a939573cd07c9250004e6c6c52e87a5ff`.
W2 merge: `d259693aa14d5f2a57686116a27b86820d3ae856`.
W3 merges: `a1d6d0dd9bbb7b430a8a498a2a415282e2f957e3` and
`a0404dbc187aaceb15091bddb381d3ca555bae77` (the current main baseline).
The unmerged W4/W5/W6/W7 heads remain respectively
`efd8e99c7947d7867a51339037c49099f816d4a0`,
`ce3bed0ae1e559e100a5405e23ea1f5fb8092a6e`,
`c2355bbad168b9c40ae9f10f912e194669169232` and the W7 baseline above.

## Cross-stage review coverage

| Boundary inspected | Invariants checked / audit disposition |
| --- | --- |
| Runtime/config/health | Managed startup is read-only and requires migrations; auth/bootstrap/local identity cannot become production defaults; docs and detailed diagnostics remain gated; unsafe environment cases stay in the full regression suite. |
| Identity/account routes | JWT claims, bounded signing-key lookup, disabled accounts, concurrent provisioning, owner-scoped reads/mutations, logout rejection and pending account-request semantics remain enforced. No request is labelled fulfilled by this audit. |
| Portfolio/source/revision | Actor → portfolio lock order; acceptance/refresh/delete rollback; shared-source last-reference removal; guessed IDs and revision pointers; immutable fields and original bytes. A01/A02/A05/A07 repair uncovered gaps. |
| Import/ingress | Shared classifiers, mapping/declaration checks, finite supported units, date/ticker rules, duplicates, resource limits, bad archives/XML and lost acknowledgement. Existing W4 adversarial and concurrent proofs are retained unchanged. |
| Jobs/worker | Transactional intent, lease expiry, stage receipts, retries and lowered budgets, competing workers, terminal states, owner disable, cancellation and supersession. Existing W5 real-process crash matrix remains required after lock repairs. |
| Observation/provider | Closed values, budgets and quality states; no external requests from core reads; owned latest revision/run selection. A03 extends W7 read locking to observation inspection. |
| Read/API consumers | Exact per-position rounding, partial/no-price/zero-denominator cases, allocation, read tokens and generated contracts. A04/A08 align the existing since-purchase API/panel with the ledger without attaching historical methodology to R1. |
| Frontend and adjacent modules | Exact/nullable values, API transport, SSR contracts and hook closure dependencies. A09 clears existing hook dependency gaps; optional analytics/provider approval and W8 navigation/session/browser work stay deferred. |
| Delivery/tracking | Prior claims are separated from current implementation, CI, review and merge state. A06 reconciles the repository feature records and GitHub execution tracker. Old B/C evidence is retained as history. |

The audit's eight additional PostgreSQL checks exercise direct-save/read lock
ordering, deletion rollback and competing activation, observation refresh/scope
and busy recovery, exact pinned since-purchase responses and metadata validation.
They supplement the existing 71 W4–W7 checks.

## Previous audit regression (historical source)

Clean repair commit: `30f27530bad7b81c55bddf69c7f4b1e25f1441f1`; tree
`1194341c1113355b37abd5d405e4abd3384c41a6`.

| Check | Result |
| --- | --- |
| Full backend and Ruff | 1,775 tests passed; 32 existing warnings retained |
| W1 runtime | Startup, seed idempotence, database/worker restart, outage readiness and recovery passed; existing volume retained |
| W2 identity | Owner isolation passed; additional 300 concurrent ownership checks and 32 repeat-safe account requests passed |
| Native PostgreSQL | All 79 checks passed; clean source before/after and disposable database/process cleanup verified |
| Frontend | All 141 tests, zero-warning lint, type checking, generated contracts and production build passed |
| Root tooling/security | All 31 tests and hash-verified committed-history secret scan passed; zero secret findings |

The final documentation commit does not alter these implementation files.
GitHub CI repeats the checks on the published audit head, including Linux parser
resource limits, fresh PostgreSQL migrations, isolated dependency installs,
advisory policies and license inventories. Live CI links and reviewed acceptance
belong to issue #59 and the audit PR; passing tests do not establish exhaustive
correctness or W8/W9 release acceptance.

## Reproduce the audit

Use the repository's locked backend environment and pinned Node/pnpm toolchain.
No command relies on private credentials or the author's temporary tool paths.

```text
python scripts/local_runtime.py up
python scripts/check_workable_core.py --stage audit
python scripts/stress_local_identity.py
python scripts/security_checks.py install --destination .local-reports/audit-tools
PINSIGHT_TEST_SCANNER=.local-reports/audit-tools/gitleaks python -m unittest discover -s scripts/tests -v
python scripts/security_checks.py scan --scanner .local-reports/audit-tools/gitleaks
```

The audit gate runs Ruff/full backend tests, W1 runtime checks, W2 identity and
all five disposable W4–W7/audit PostgreSQL proofs. Run the frontend frozen install,
all `test:*` scripts, lint, build, type checking and API regeneration checks as
defined in `.github/workflows/ci.yml`. CI also performs current dependency,
secret and license checks. Reports are sanitized; raw private inputs are not
artifacts. Do not delete the existing synthetic runtime or backup volumes.

## Review sessions and attachment sequence

The agendas and suggested durations in the audit plan are ready for sessions
A–F. Dates and attendees remain to be chosen; no calendar invitations are implied.
Use existing drafts rather than duplicate PRs. Each session records findings,
decisions and follow-ups in GitHub. The proposed dependency order is:

`W4 #54 → W5 #56 → W6 #57 → W7 #58 → audit PR`.

After an explicitly authorized merge, retarget/rebase descendants as needed,
verify CI on the resulting source and run the attachment checks. Green local
tests or CI do not silently approve a merge. Review the audit's transaction and
scope fixes before accepting the affected earlier stages.

W8 browser/navigation/session experience and W9 local release/account-fulfillment
acceptance remain open. India-only hosting/storage operations, provider rights,
license compatibility and repository-admin enforcement remain separate release
gates. Nothing here enables deployment, paid services or real customer feeds.
