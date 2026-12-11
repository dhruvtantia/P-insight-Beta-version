# W1 Local Runtime Checkpoint

Status: BUILDING / verification in progress. Baseline: b8c23d672894f88e5014f9b7cf1ebba7e0832ae2.

The sections below record the original infrastructure-only slice. The W1 candidate
now includes `compose.w1.yml`, the local runtime launcher, guarded seed/reset,
and the report-producing gate. Use [LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md)
for current commands and [tracker #47](https://github.com/dhruvtantia/P-insight-Beta-version/issues/47)
for acceptance status. Do not interpret the historical missing-item list below
as the current implementation inventory. Reviewed merge remains pending.

## Current worker boundary

W5 replaces the original probe-only worker with the PostgreSQL queue/outbox
worker. Its readiness checks both the schema and worker loop. Provider mode is
offline by default; no Redis or live provider is required. The historical notes
below remain W1 evidence; see [W5_DURABLE_JOBS.md](W5_DURABLE_JOBS.md) for execution,
recovery, ownership and crash acceptance.

## Completed slice

- PostgreSQL and optional Redis ports bind to 127.0.0.1 only.
- Container names are Compose-project-scoped to avoid collisions across checkouts.
- Redis requires the explicit `cache` profile; no durable queue is claimed.
- Regression test protects these properties.

## Verification

Performed on Docker Engine 29.6.1 using project `pinsight-w1-proof`, a new
named volume and host port 55432. No real user data or hosted services used.

- Compose configuration validation passed.
- Local compose and runtime safety suites: 93 passed (18 existing warnings).
- PostgreSQL became healthy.
- Alembic migrated an empty PostgreSQL database through both revisions to
  `e0c9b9255b45`.
- After a PostgreSQL restart, `verify_managed_schema()` passed.
- Test container stopped afterward; test volume retained.

## Remaining W1 gates

1. Reproducible API build and startup using locked dependencies.
2. Separate worker runtime contract; durable processing remains W5 work.
3. Explicit local-only environment and two-user deterministic seed command.
4. Safe named-environment reset and complete evidence-producing local gate.
5. Fresh-checkout rehearsal, full CI and review before merge.

This file does not mark the local working core complete. The Compose file still
starts infrastructure only, not a usable browser application. Use only synthetic
data with the development credentials. Existing main-checkout volumes must not
be deleted or reused for disposable verification.
