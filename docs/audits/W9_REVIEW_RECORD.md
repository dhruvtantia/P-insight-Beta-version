# W9 review — 2026-12-12

Reviewed baseline: draft [PR #63](https://github.com/dhruvtantia/P-insight-Beta-version/pull/63),
head `a86980242559ef33098e69163fdd4c5f556fbb00`, above merged W8
`c2a31dfea46775474bf8961a9858988adb4d4b03`. Baseline local/CI evidence remains
in [the W9 evidence record](../evidence/lwc-2026-12-11/README.md). This review
does not authorize merging, provisioning or customer-data use.

## Review coverage

Inspect request/receipt replay, leases and stale publishers, export ownership
and limits, deletion table policy, transaction ordering, retention, migration
compatibility, restore reconciliation, authenticated UI/session boundaries,
runtime guards and the native/browser acceptance harness. Recheck W0–W8 using
the complete core gate, rather than substituting focused W9 tests.

## Reproduced findings and repairs

| Finding | Failure before repair | Repair and regression |
| --- | --- | --- |
| R01: unbounded subject-lock waits (P2) | Authentication and account effects entered the advisory barrier before installing database budgets. A held conflicting lock waited until the test's independent two-second statement timeout, instead of the configured 150 ms lock timeout. | Install transaction-local budgets before either shared/exclusive advisory lock, and before account claim/retention work. Real PostgreSQL contention must return lock-timeout SQLSTATE `55P03` within one second for both authenticated and effect-side entry. |
| R02: retention can lose an accepted retry (P1) | Collector child/parent deletes reused an unlocked terminal-request subquery. At READ COMMITTED, a collector waiting on an expired failed request could delete it after an owner committed a retry; the new receipt was also lost. The native test reproduced the missing pending row after successful retry acceptance. | Lock and materialize up to 100 eligible terminal request IDs with `FOR UPDATE SKIP LOCKED` before deleting their children and parents. A concurrent owner retry is skipped and survives with its replay receipt. The test synchronizes on the collector's actual PostgreSQL lock state or completed skip, not a timing guess. |

The two new PostgreSQL groups failed on the pre-repair implementations, then
passed after repair. The full construction W9 rehearsal passed all **15 groups**,
including the existing crash/lease, ownership, expiry, all-table erasure and
quarantine restore cases. Ruff and 41 focused account/identity tests also passed.
Dirty-source construction checks are diagnostic evidence, not final acceptance.

## Final acceptance procedure

Run the original complete clean-source command from the evidence README with
the documented pinned tools. The native matrix is now **98 groups**: W4 20,
W5 24, W6 16, W7 15, audit eight, W9 15. Backend/frontend/browser/tooling suites
remain mandatory, along with production build, lint, types, generated API,
dependency and history-security gates. Bind each report to the reviewed source;
verify disposable process/database cleanup and private backup removal.

The PR owns the resulting exact-head local/CI status, downloaded artifact
verification and any later attachment checks. Old 96-group W9 records describe
the earlier implementation and must not be relabeled as proof of these repairs.
No independent human approval, W9 merge or release acceptance is fabricated.

## Remaining scope

Real provider invitations/recovery, actual vendor session lifecycle and
production account fulfillment remain gated in #51/#52. In particular, the
current fulfillment switch deliberately rejects staging/production; deployment
requires a separately reviewed provider/retention/storage adapter and complete
customer lifecycle tests. Synthetic SDK transport tests do not prove recovery
links, signed-out browser behavior or mail delivery against an actual vendor.

See [launch readiness](../LAUNCH_READINESS_2026_12_12.md) for the local demo,
external service roles and outstanding owner decisions. Implementation pauses
after review/verification for that stocktake; optional modules do not start here.
