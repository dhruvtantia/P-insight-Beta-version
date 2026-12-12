# W9 local working-core release rehearsal

Status: LOCAL_VERIFIED / CI_VERIFIED; draft PR #63 awaits reviewed attachment. Owner: M13/M2; tracker #47, fulfillment #52.
Baseline: merged W8 `c2a31dfea46775474bf8961a9858988adb4d4b03`, tree
`490ac44a769ee093077b16eff09b38cc2c33e5e7`. Its clean local gate and CI #135
passed 1,832 backend, 161 frontend, 83 PostgreSQL, 18 browser and 31 tooling tests.

## Ordered implementation and verification

1. Define guarded synthetic account fulfillment, persistence, retention and ownership.
2. Implement durable claim/recovery, private bounded export and atomic erasure;
   prove every application table has an explicit data policy with two owners.
3. Add authenticated account controls independent of portfolio availability;
   preserve command identities across uncertain responses, fence downloads by session.
4. Run disposable PostgreSQL/browser rehearsal: CSV/XLSX, process restarts,
   PostgreSQL queue outage, fault matrix and isolated backup/restore reconciliation.
5. Run the unchanged W0–W8 gate, frontend production checks, dependency/security
   checks and tooling tests; bind all sanitized reports to exact source.
6. Publish local evidence at `docs/evidence/lwc-2026-12-11/README.md`, draft PR,
   exact-head CI and issue checklist. LWC acceptance requires reviewed attachment.

## Account contract

Export/delete remain opt-in for development/test synthetic identities only.
The existing worker processes durable account leases when enabled; base W1 keeps
fulfillment disabled. Request acceptance is not completion. Effects and completed
status commit atomically. Expired leases recover with bounded attempts. Stable
owner-scoped command keys replay the same request after lost acknowledgements.
Failures expose reason codes, never exception bodies or credentials.

Export is an authenticated owner-only ZIP stored privately in PostgreSQL, capped
at 64 MiB and 100,000 rows, with a 24-hour lifetime and actual garbage collection.
It contains owner data and original source bytes, with an explicit table policy;
unknown application tables fail closed. Authentication/lease credentials and
nested export binaries are excluded. Download responses are private/no-store.

Erasure removes attributable private data, jobs, source bytes and old exports in
one transaction. A disabled minimal identity tombstone and hashed erasure ledger
prevent reprovisioning and permit restore reconciliation. Shared benchmark data
and unattributable legacy rows are preserved. Minimal request/audit metadata has
a local 30-day policy; tombstone/ledger retention remains until an approved
provider deletion/retention policy replaces it. These are technical local rules,
not a claim of regulatory approval. Stale authenticated writes and worker effects
must not resurrect erased accounts. Restore runs only in quarantine and reapplies
newer erasures before it can be exposed.

Local identities have no passwords. Recovery must honestly report provider
unavailability; no local email or recovery request may be falsely completed.
The approved-provider SDK adapter may be protocol-tested without provisioning;
actual identity/email/India processing acceptance remains #51/#52.

## Scope and attachment

All fixtures, dumps and screenshots are synthetic. Raw dumps, exported ZIPs and
private logs remain ignored/private; CI uploads sanitized reports and explicitly
allowlisted screenshots only. No service provisioning, customer records, public
release, paid service, provider activation or W9 merge is implied. A passing core
gate means a local rehearsal candidate; reviewed PR/issue acceptance stays explicit.

## Implementation checkpoint

Account persistence, claim/fencing, bounded private exports, atomic all-table
teardown, honest recovery, account UI and durable commands are implemented.
Focused rollback/lease/ownership/retention tests and real PostgreSQL/browser
rehearsals passed during construction. The final core command now executes W0–W9
and refuses stale source/cleanup evidence. Local run instructions, the complete
fault matrix and remaining review/activation gates are in the evidence README.

Findings repaired while building include legacy SQLite request contention,
disabled-owner job cancellation compatibility, safe schema rollback before any
erasure, legacy unleased processing recovery, seed-based resurrection, session
fencing for binary downloads and an acceptance-harness container-name collision.
A PostgreSQL failing-before case also caught shared export locking: exports now
wait for in-flight legacy-owned writes before taking a coherent snapshot.
No failed or dirty-source construction run is final acceptance evidence.


The release rehearsal also pins pnpm's virtual-store layout across CI/local mode
changes while retaining `verifyDepsBeforeRun: error`. Frozen-install rejection
and native-binary checks pass in both modes. Maintenance tools must be installed
from the hash-locked tooling requirements in a valid environment; an expired
cached virtual environment is not application acceptance evidence.


## Final implementation verification

The [evidence report](evidence/lwc-2026-12-11/README.md) binds the complete local
core gate and CI #140 to `9af20ffb3523a095a424a21357e265f558ec16b0`:
1,857 backend, 164 frontend, 96 native PostgreSQL, 19 browser and 31 tooling tests.
Source identity, cleanup, private backup removal and six screenshot hashes are
verified. W0–W8 regressions remain green. W9 PR #63 is a review candidate; local
working-core acceptance and real-provider activation remain separate decisions.

## Review corrections

The [W9 review record](audits/W9_REVIEW_RECORD.md) adds two reproduced
PostgreSQL regressions: bounded subject-lock acquisition and retention cleanup
concurrent with an accepted retry. Both are repaired. W9 now has 15 native groups
(98 across the full native matrix); the PR records current exact-head local/CI
verification. The counts above remain the earlier implementation evidence.
The [launch stocktake](LAUNCH_READINESS_2026_12_12.md) separates the local core
from real-provider, hosted-operation and release acceptance.
