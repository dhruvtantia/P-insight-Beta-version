# Synthetic staging and private-pilot acceptance checklist

Prepared 2026-12-12. Status: **NOT EXECUTED — infrastructure not provisioned**.
Scope: [deployment proposal](INDIA_DEPLOYMENT_PROPOSAL.md) and
[data-flow review](INDIA_DATA_FLOW_REVIEW.md). Baseline: reviewed W9
`7657abd6bd248c77d117de5392d7536558a435cf`, draft PR #63, not merged.

W9's existing passing local/CI checks prove that code baseline; they do not tick
these hosted checkboxes. Each result needs a dated exact source/image digest,
environment/region, sanitized report and accountable reviewer. No credentials,
real customer fixtures or raw private diagnostics go into the evidence bundle.

## Before provisioning

- [ ] Owner accepts the local core and authorizes the W9 merge; exact merged
  source passes post-merge regression before becoming the release baseline.
- [ ] Owner approves the selected provider, Cognito adapter work, scope and
  synthetic staging budget. Record billing entity/currency, actual INR quote,
  tax/FX treatment, domain upfront cost and all allowance confirmations.
- [ ] Account/domain/billing and root-recovery owners are named; MFA, federated
  access and least-privilege staging/production roles are agreed.
- [ ] Pilot baseline remains up to 25 invited users / roughly five simultaneous
  users. Single-host/Standard-DB recovery trade-offs and operational coverage
  are explicitly accepted; stronger availability is not claimed.
- [ ] Data-flow owner decisions, retention and support constraints are recorded.
  All real-data gates remain closed while material questions are unresolved.
- [ ] Review the non-provisioning configuration, quotas, migration/rollback plan,
  credential bootstrap/rotation and resource inventory before creation.

## Runtime, access and persistence

- [ ] Read back actual AWS accounts, `ap-south-1`, instance architecture/sizes,
  private disk encryption, database blueprint/version, encryption and endpoints.
  Require PostgreSQL 16 compatibility; resolve actual minor-version differences.
- [ ] Staging and production have distinct accounts, identity pools, secrets,
  storage and databases. Deny staging credentials/network access to production.
  No production data is used to seed or diagnose staging.
- [ ] Only the reviewed HTTPS proxy/application ingress is public. Database
  public mode is off, worker probes are internal, and operator endpoints are
  protected. Verify firewall/ingress independently of CORS and hidden routes.
- [ ] Read back Python/Node/pnpm versions and image digests. Install using frozen
  locks/hash checks; run integrity/advisory/license/secret gates and review any
  dated exception before it expires. No fallback install or engine bypass.
- [ ] Build separate hosted images and entrypoints. Local fixture/fulfillment
  guards remain intact. Managed startup checks schema read-only and rejects
  local identities, missing auth, SQLite/bootstrap, debug/docs and invalid CORS.
- [ ] Migration runs once under a separate controlled role after a verified
  regional backup. Runtime roles cannot administer schema or read other roles'
  secrets. Managed TLS verifies CA and hostname; wrong CA/endpoint fails.
- [ ] Containers run non-root with reviewed CPU/memory limits, read-only roots
  and encrypted private writable mounts. Check TMPDIR, logs, certificates,
  swap/core-dump behavior, stale temp files and low-disk failure.
- [ ] Workload credentials use narrowly trusted temporary roles, with tested
  expiry, rotation and revocation. Confirm the cost/operation of the CA/credential
  mechanism; never invent an ordinary Lightsail instance profile.
- [ ] Worker readiness checks current successful database cycles and stale
  heartbeats; supervisor restart and shutdown do not lose accepted work.

## Real identity and customer lifecycle using test accounts

- [ ] Invitations-only onboarding, initial password challenge and verified
  account state work on the selected provider; public signup stays disabled.
- [ ] Validate exact issuer, client/audience, token type, algorithm/JWKS, expiry,
  malformed claims and key rotation. No Supabase/Cognito token-shape fallback.
- [ ] Test refresh, logout/current-refresh revocation, backend access-token
  rejection, reload, expiry, account switching, late responses and multi-tab
  changes; retain the existing session generation/credential fencing.
- [ ] Recovery email/update succeeds from a previously signed-out browser as
  well as a new one. The signed-out marker cannot discard an intentional,
  verified recovery. Invalid/expired/reused links and user changes fail safely.
- [ ] SES identity and sending configuration are explicitly Mumbai, with no
  alternate/global fallback. Verify DNS sender records, delivery/bounces and
  rate limits; inspect message bodies for absence of portfolio data/tracking.
- [ ] Production fulfillment has a reviewed explicit mode; acceptance is distinct
  from completion. Test provider disable/delete failures, restart/retry, lease
  fencing and failures between provider effects, DB effects and journal writes.
- [ ] Owner-only export returns actual stored/original data; foreign requests,
  expiry, GC and stale-session binary reads fail safely. Test the largest
  permitted export over throttled mobile bandwidth; choose a bounded transport
  policy that works without weakening authorization or session fencing.
- [ ] Erasure covers every classified application table, provider state and
  private artifacts, preserves another owner, and cannot be undone by seeding
  or stale API/jobs. Audit/retention rules and the independent erasure journal
  match the approved policy.

## Product journey and cross-stage regression

- [ ] Golden and malformed CSV/XLSX, mapping/review corrections, unsupported
  inputs, duplicate/lost confirmations and deterministic counts pass.
- [ ] Portfolio create/list/rename/switch/refresh/delete, revisions, original
  sources, job progress/cancel/retry and browser reload remain coherent.
- [ ] Verify quantities/cost/value/allocation/unrealized P&L with independent
  fixtures, units, source/as-of labels and honest missing/partial coverage.
- [ ] Core/upload are explicitly enabled. Deferred/legacy/external-provider
  paths reject direct API/URL/job access; no live quotes, AI, broker or billing
  behavior is fabricated or silently activated.
- [ ] Two test owners cannot read/mutate each other's records/files/jobs/exports;
  test IDs, caches, concurrent operations and stale results on desktop/mobile.
- [ ] Full W0–W9 regression passes on exact candidate source. Preserve unit,
  frontend, PostgreSQL, browser, build/lint/types/generated-contract, dependency,
  security and tooling checks; counts must match the actual changed suites.
- [ ] Browser accessibility, keyboard/touch, narrow layout and usable error,
  empty/loading/partial states pass. Synthetic screenshots are inspected.

## Faults, backup and rollback

- [ ] Kill API immediately after acceptance; replay the same command after
  restart and verify one durable effect. Repeat worker kills before/after commit.
- [ ] Inject database/queue outage and recover explicitly; job lease recovery,
  timeouts, cancellation and stale publication cannot corrupt accepted state.
- [ ] Verify lock budgets and concurrent retention/retry preservation on the
  actual managed role; include the two W9 review regressions.
- [ ] Confirm automatic recovery is enabled, its latest restorable timestamp
  and regional destinations. Monitor failed/late backups; retain source bytes.
- [ ] Restore a backup predating deletion into regional quarantine. Obtain the
  independent latest erasure journal, replay it, reconcile provider state,
  verify surviving owner/source hashes, then permit exposure. Missing or stale
  journal evidence blocks exposure.
- [ ] Exercise journal/store/key unavailability. Acknowledged erasures are not
  resurrected; backup retention/version cleanup cannot delete the only required
  journal or recovery copy.
- [ ] Measure general RPO ≤15 minutes and RTO ≤4 hours within agreed coverage,
  including operator actions. Record gaps honestly; do not infer these from a
  successful `pg_restore` or seven-day retention window.
- [ ] Roll back an application release using a known compatible image/config.
  Test schema compatibility and forward-fix/recovery procedures; never discard
  an erasure ledger or blindly downgrade a post-erasure database.
- [ ] Confirm disposable test targets and private dumps are removed, active
  service/volume inventory is accurate, and retained backups follow policy.

## Residency, operations and capacity

- [ ] Walk every row in the data-flow register against actual endpoints,
  mounts, provider settings and outbound traffic. Verify no foreign proxy,
  private CDN/cache, telemetry, support export or account-region fallback.
- [ ] Seed synthetic sentinels in files/identity/request fields; search logs,
  alerts, crash paths, screenshots, CI artifacts and exception messages for
  unintended disclosure. Keep raw diagnostics private and regional.
- [ ] Trigger API/worker/database readiness, oldest-job, backup-age, low-disk,
  CPU-credit and certificate-expiry alerts. A named operator receives sanitized
  notifications within five minutes; coverage and escalation are documented.
- [ ] Run the approved five-active-user workload with realistic allowed files,
  two concurrent uploads, refresh/export/download and worker activity. Record
  p50/p95 latency, queue age, RSS, CPU credits, connections and storage growth.
  Proposed targets: routine read p95 ≤2 s; 1 MiB upload acceptance p95 ≤10 s;
  no OOM/lost accepted work. Validate normal/degraded behavior separately.
- [ ] Quotas/rate limits bound per-owner storage, imports, export creation and
  public authentication abuse. Test clear retry/rejection behavior. Establish
  actual capacity before increasing the pilot or enabling additional modules.
- [ ] Read actual regional prices/usage, including retained versions, snapshot
  bytes, transfer, secrets, registry, domain and taxes. Confirm the full quote
  fits the approved envelope; verify budget/forecast alerts and teardown costs.
  Alerts are not hard caps, and stopping a Lightsail resource does not end billing.
- [ ] Required checks, PR promotion and environment protections are effective;
  exact source/digest is attached to the release. No self-approval bypass or
  production secrets/data in global CI; initially use controlled manual
  promotion executed through the approved regional operator path.
- [ ] Privacy/retention/disclosures, artifact licenses/notices, data-provider
  rights for enabled functionality and support/incident ownership are accepted.
  Future subscriptions remain disabled until their separate paid-release gate.

## Go/no-go record

- [ ] Every required result is attached to the exact candidate and has an owner;
  material failed/missing checks are resolved without weakening guards.
- [ ] Owner explicitly accepts the local product, hosted synthetic rehearsal,
  measured cost/capacity/recovery and all real-data policy decisions.
- [ ] Owner separately authorizes a small invited real-data pilot. State its
  scope, limits, support channel, operator and rollback/pause conditions.

Synthetic staging completion is not public or paid launch approval. Retain the
full-roadmap plan; grow users/availability only after measurements and an updated
cost/operations review. This file contains no executed acceptance claims.
