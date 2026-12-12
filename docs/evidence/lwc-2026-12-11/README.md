# Local working-core rehearsal — started 2026-12-11 (Toronto)

Final verification: 2026-12-12 (America/Toronto).

Status: LOCAL_VERIFIED and CI_VERIFIED implementation candidate in
[draft PR #63](https://github.com/dhruvtantia/P-insight-Beta-version/pull/63).
Local working-core acceptance and W9 merge remain subject to reviewed attachment.

Exact local/CI implementation source: `9af20ffb3523a095a424a21357e265f558ec16b0`,
tree `2d83ad6f5dd76952be38a58e976d699d0060336a`.
[CI #140](https://github.com/dhruvtantia/P-insight-Beta-version/actions/runs/48944041034)
and the complete clean-source local checklist passed: **1,857 backend, 164
frontend, 96 native PostgreSQL, 19 real browser and 31 tooling tests**. The native
matrix is W4 20, W5 24, W6 16, W7 15, audit eight and W9 13; the browser matrix is
18 W8 desktop/mobile cases plus W9's combined two-viewport account lifecycle.

Ruff, frontend lint/build/types/generated contracts, Python package/lock/advisory
checks, frontend advisory checks and committed-history scanning passed. The
scanner covered 205 commits with zero findings. All source/cleanup reports and
six synthetic screenshot hashes match downloaded CI ZIP digests. All 25
application tables have an explicit ownership/retention policy. There are **34
non-failing backend warnings** (including two additional Alembic warnings from
the new migration test); they were not suppressed.

The isolated interactive W9 Compose profile also passed API/worker readiness,
actual worker export fulfillment, private/no-store download and other-owner
404 checks, then stopped with its synthetic volume retained. Desktop and mobile
account screenshots were visually inspected and WCAG A/AA scans passed.

CI #140 attempt 1 stopped during Playwright OS setup when an unrelated
Microsoft apt repository returned 403. Attempt 2 passed the complete checks;
no test or verification guard was disabled.

This evidence update changes documentation only; the draft PR records the final
head and its repeated exact-head CI/artifact check. No independent human review,
W9 merge or release acceptance is implied.

## Baseline and environment

W8 reviewed head `cb9c87a259b59739f22336388618a3579c2c6891` merged through PR #62
at `c2a31dfea46775474bf8961a9858988adb4d4b03`, tree
`490ac44a769ee093077b16eff09b38cc2c33e5e7`. Reviewed CI #134 and merged CI #135
passed. Downloaded ZIP digests, source/cleanup reports and screenshot digests
were verified. Local merged results: 1,832 backend, 161 frontend, 83 PostgreSQL,
18 browser and 31 tooling tests; zero history scanner findings in 198 commits.

W9 contract precedes implementation at `5b89919ccff10d09dfd1df9df858231d9847971e`.
Toolchain: Python 3.12.13, Node 24.19.0, pnpm 11.15.1, PostgreSQL 16; all application
and test dependencies use the existing locks. Playwright 1.65.1 uses installed
Chromium in CI or explicitly selected local Chrome. No provider keys are used.
Observed local PostgreSQL: 16.16 (Debian 16.16-1.pgdg13+1), image
`postgres@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a`.
CI uses Ubuntu 24.04 with the pinned Python/Node/pnpm files and PostgreSQL 16.
GitHub retains the allowlisted reports/screenshots for 14 days; this source and
summary remain in the repository and the commands can reproduce the checks.

## Repeatable verification

From a clean checkout, install the locked backend development and maintenance
requirements in separate environments following `docs/RUNTIME_SAFETY.md` and
`docs/W8_CORE_BROWSER.md`; install frontend packages with `pnpm install
--frozen-lockfile`, and Playwright Chromium with `pnpm exec playwright install
--with-deps chromium`. Install the pinned scanner using
`python scripts/security_checks.py install --destination /tmp/pinsight-secret-tools`.
Set the maintenance interpreter and scanner paths, then run from repository root:

```sh
python scripts/local_runtime.py up
export PINSIGHT_EXPECTED_COMMIT="$(git rev-parse HEAD)"
export PINSIGHT_DEPENDENCY_PYTHON=/path/to/maintenance/bin/python
export PINSIGHT_SECRET_SCANNER=/tmp/pinsight-secret-tools/gitleaks
export PINSIGHT_TEST_SCANNER="$PINSIGHT_SECRET_SCANNER"
CI=true python scripts/check_workable_core.py --stage core
python scripts/local_runtime.py stop
```

`python` above is the locked backend development interpreter. Node/pnpm must be
on PATH. If pnpm is installed as a separate CLI file, set `PINSIGHT_PNPM_CLI` to
its absolute path. Local Chrome can be selected with
`PINSIGHT_BROWSER_CHANNEL=chrome`. Missing tools, failures, mismatched source or
cleanup failures must fail the gate. Each child writes sanitized evidence under
ignored `.local-reports`; raw logs, ZIPs and backups are never CI attachments.

The core gate runs all W0–W8 native/browser regressions, W9 account/browser and
restore tests, Python package/lock/advisory checks, all frontend tests/lint/build/
types/generated contracts/advisories, root tooling tests and committed-history
secret scanning. CI independently repeats those stage checks on the PR source.

The final original local core command completed on clean, unchanged source
with fresh hash-locked maintenance tools and a consistent pnpm policy cache.
The [local status record](local-verification.json) lists every check;
[CI verification](ci-verification.json) records the independent complete CI
result. Intermediate failed/diagnostic runs were excluded from acceptance.
Browser whole-test retries remain disabled.

The pnpm layout is pinned across CI/local modes, with strict frozen-install
rejection and native-binary checks proven in both modes.

## Fault and inspection matrix

| Fault or journey | Evidence exercised on W9 source |
| --- | --- |
| Fresh migration, W8 upgrade, seed two owners | W9 PostgreSQL rehearsal; pre-erasure schema downgrade/upgrade |
| Golden CSV/XLSX, decimal/read parity | W4/W7 PostgreSQL and W8 desktop/mobile browser journeys |
| API kill immediately after acceptance | W5 and W9 persisted acceptance/outbox replay |
| Worker kill before/after every stage | W5 native 24-case matrix, including child computation and leases |
| PostgreSQL queue outage | W1 readiness/recovery; W9 queued work survives pause and explicit worker restart |
| Provider deadline/partial/missing/stale | W5 bounded timeout, W6 normalized provenance and W8 partial valuation |
| Duplicate confirmation, refresh race | W4/W5/W7 concurrency/fencing plus W8 lost receipt reload |
| Portfolio deletion during work | W5 native deletion and W0–W7 atomic deletion audit |
| Account deletion during queued work | W9 exclusive subject barrier, all-table row-count reconciliation and other-owner preservation |
| Logout during work or download | W8 late-session browser case and W9 delayed binary transport fences |
| Malformed file and mapping | W4 parser/archive limits and W8 desktop/mobile invalid upload recovery |
| Account effect crash before commit | W9 actual SIGKILL; no artifact before commit; lease retry creates exactly one |
| Lost export acknowledgement | W9 browser reuses saved command through reload, with one durable request |
| Coherent account export | Exclusive subject barrier waits for an authenticated legacy write, then exports its committed value |
| Export ownership/expiry/retention | W9 foreign 404, expired 410, actual content GC and minimal audit TTL |
| Backup predating erasure | Private pg_dump restore into new quarantine DB; newer ledger replay blocks resurrection and preserves other-owner byte hashes |
| Unsafe rollback | Schema downgrade refuses an existing erasure ledger |
| Portfolio/feature outage | Account page loads without either provider; synthetic recovery states unavailable honestly |

All financial rows are synthetic. Tests compare stored rows, authenticated API
responses, raw original-file hashes, request/job states and browser rendering.
Desktop/mobile account screenshots and WCAG A/AA scans are required. The W8
upload/holdings screenshots and all 18 earlier browser cases remain mandatory.

## Interactive local version

W9's fixed `pinsight-w9-local` project owns a separate database volume and API
port, leaving W1's fixtures and volume alone:

```sh
python scripts/local_release.py up
python scripts/local_release.py check
# In another terminal, from frontend/:
NEXT_PUBLIC_API_URL=http://127.0.0.1:58009 NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED=true pnpm dev --hostname 127.0.0.1 --port 3009
```

Open `http://127.0.0.1:3009/login`, choose a synthetic account and use synthetic
files only. Account/privacy is available from navigation, even if core features
are unavailable. Deletion signs out after acceptance; the worker alone records
completed erasure. Reseeding never recreates erased fixtures. To start a new
rehearsal, stop the frontend and use the explicit destructive synthetic reset:

```sh
python scripts/local_release.py stop
python scripts/local_release.py reset --confirm-delete-synthetic-data
```

The commands cannot select another project or database. Stop retains W9 data;
reset removes only this named synthetic project's volumes.

## Limits and review checklist

- Local synthetic candidate only; no public/customer-data/India-hosted release.
- Account fulfillment is disabled in W1 and outside explicit local identities.
- Local identities have no passwords. SDK recovery/update transport is tested
  without sending mail; real provider/email/residency acceptance remains #51/#52.
- Exports are bounded to 64 MiB/100,000 rows, private, and expire after 24 hours.
  Minimal request/audit metadata expires after 30 days; disabled identity and
  hashed erasure ledger remain pending an approved provider retention policy.
- Unattributable legacy data and shared benchmarks are explicitly preserved.
  Unknown tables or ownership corruption fail closed; no success is fabricated.
- A worker started during a database outage is not admitted as healthy; the local
  queue drill explicitly restarts it once PostgreSQL has recovered.
- A backup may contain erased data until restore reconciliation. Never expose an
  unreconciled backup; the drill's private dump is destroyed with its resources.
- Existing backend deprecation/test warnings remain visible and counted.
- [x] Final clean-source local core gate and all artifacts verified on the source above.
- [x] Exact-head GitHub CI and sanitized artifacts verified on the source above.
- [ ] Reviewed PR, explicit merge authorization, post-merge regression.
- [ ] Owner marks the local working core accepted in #47.

The final two items are attachment/release decisions; implementation or green
CI alone must not mark them accepted. No W9 merge or deployment is performed by
this evidence record.
