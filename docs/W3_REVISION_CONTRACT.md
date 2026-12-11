# W3 Revision Contract

W3 starts from merged main `68f8282`. This document defines the revision
boundary and its staged attachment to upload commands. W2 ownership remains required.
Portfolio origin labels are defined separately in [DATA_PROVENANCE_CONTRACT.md](DATA_PROVENANCE_CONTRACT.md).
With local market access disabled, upload still accepts and serves positions,
but enrichment/price/history provider calls are skipped and missing observations
are reported as unavailable. This does not make background work durable.

## State Transitions

- A portfolio is the stable owner-scoped container. Its `active_revision_id`
  is nullable for pre-W3 portfolios; old holdings remain readable during rollout.
- A source object is identified by the owner's SHA-256 digest. Metadata only is
  stored in this slice; raw bytes require a private storage adapter in W4.
- The caller owns the database transaction. An accepted revision is staged with
  immutable holding payloads and the active pointer in that transaction; only
  the caller's commit makes them visible. Revision numbers are
  unique within a portfolio and increase by one under a portfolio row lock.
- Repeating the same owner/idempotency key returns the original revision.
  Reusing that key for a different portfolio or digest is a conflict.
- Failure before commit leaves the previous active revision and legacy holdings
  unchanged. Revisions are append-only except when their portfolio is deleted.
- A concurrent source-digest uniqueness conflict aborts the whole caller
  transaction; the command layer must retry from a fresh session. No nested
  savepoint may commit source metadata independently of revision acceptance.

## Ownership And Attachment

Every revision read requires both `user_id` and `portfolio_id`; a guessed ID
returns no row. The acceptance API is internal. Authenticated upload routes
pass the original file bytes into the same transaction as their visible holding
rows, storing only a digest and metadata. Authenticated uploaded-portfolio
refresh first snapshots any legacy holdings, then accepts the new revision in
the same transaction as its replacement holdings. Missing source bytes fail
closed. The pre-refresh snapshot flushes without committing, so it does not
release the portfolio row lock or survive failed revision acceptance. If that
snapshot fails, refresh aborts and preserves the prior holdings and revision.
The post-refresh snapshot is best effort after acceptance commits. A read-only
`GET /api/v1/portfolios/{portfolio_id}/revisions/active` route returns the
accepted revision only to its owner. Main uploaded-provider and portfolio-read
paths still serve the mutable holding projection, but verify its ticker,
quantity, average cost, asset class, currency, purchase date and notes multiset
against the active immutable revision before returning it. Newly accepted
uploads use the same Equity/INR defaults as persistence, while legacy backfill
revisions preserve their original nullable values. Enrichment fields such as
price, name and sector may change without changing revision identity.
An inconsistent projection fails closed; legacy portfolios without a revision
remain readable. Shared read locks prevent an in-flight refresh from mixing
two committed versions on PostgreSQL. Private computation caches use the
persisted revision ID when present and retain the timestamp fallback for legacy
portfolios. W4 owns retry-stable HTTP import command IDs; this W3 read guard
does not change command idempotency.

Both upload paths now carry owner and revision identity into enrichment, price,
pre-warm and history work. Each database mutation checks and locks the portfolio
row until commit, so old work cannot publish into a newer accepted import.
History status uses a revision tag to ignore late updates from older tasks.
Broker sync records a deterministic canonical holdings snapshot digest and
accepts a revision in the same transaction as its holdings replacement. A slow
broker response is rejected when the revision changed during fetch, and a
failed sync rolls back staged holdings before persisting its error state.
These are local fencing measures, not durable background work. W5 still needs
jobs, stages, outbox dispatch, retry and restart recovery.

## Legacy Backfill

Run `python -m app.commands.backfill_portfolio_revisions` from `backend/` to inspect
eligible counts. Add `--audit` for a read-only JSON report containing only
eligible, ownerless, inconsistent and projection-mismatch portfolio IDs; it
never prints holdings or owner details. Before writing, pause all portfolio
writes, run `--audit`, review every ownerless and inconsistent ID, and resolve
all projection mismatches. To write, rerun with `--apply --expected-count N`,
where `N` matches the audited eligible count. If ownerless rows were reviewed
and must remain untouched, add `--ack-ownerless`; without it application stops.
The command also stops if an existing revision disagrees with visible holdings.
Each portfolio commits independently; a failed
portfolio stops the command and can be retried after investigation. Only owned
portfolios with holdings and no existing revision are eligible. Ownerless rows
are left untouched for explicit ownership review, and portfolios with revisions
but no active pointer block application. The source object is explicitly marked
as a legacy database snapshot with no stored original file bytes; its digest is
of canonical serialized legacy holdings, not the original upload. Existing
holdings remain in place for old reads throughout this rollout. Pause all
portfolio writes before applying backfill; inspect the actual eligible count
and ownerless rows first. The live-data backfill has not been run. A disposable
PostgreSQL proof migrated, seeded
two synthetic portfolios, backfilled both, retained two legacy holdings, and
reported zero eligible portfolios on a second dry run.

A separate disposable PostgreSQL rehearsal of the read-only audit found one
eligible and one ownerless synthetic portfolio. Application without
`--ack-ownerless` stopped without changing either; application with the flag
backfilled only the eligible owned portfolio. The project and volume were
removed. This is not evidence about the actual local portfolio database.

A second disposable PostgreSQL proof accepted an authenticated upload,
refreshed it to revision 2, verified the visible holdings, deleted the
revisioned portfolio, and confirmed a staged refresh failure preserved its
prior active revision and holdings. The proof project and volume were removed.

The actual local W1 Docker volume was confirmed synthetic-only and stopped
before migration. A cold archive was restored into the separate persistent
`pinsight-w1-pre-w3-backup_data` Docker volume and booted successfully; it
matched W1 schema `8d2f0c1e6a72`, two portfolios, two holdings, zero ownerless
rows and two exact W1 fixture descriptions. With API and worker stopped, the
original local volume migrated to `9c6e8f4a2b11`. The first read-only audit
found eligible IDs `[1, 2]` and no ownerless, inconsistent or mismatched rows.
Because their old `source=manual` did not prove origin, the migration left them
`unknown`; the guarded local seed then identified only their exact W1 fixture
descriptions and relabeled them `mock/synthetic`. A second audit was unchanged;
guarded `--apply --expected-count 2` backfilled both. The final audit found
zero eligible, ownerless, inconsistent and mismatched rows, with two visible
holdings and two active revisions. Local API smoke checks showed the synthetic
classification, missing price as `unavailable`, owner revision read and a 404
for the other fixture identity. All runtime containers were stopped afterward.
The original volume and separate backup volume are retained; no real portfolio
data was used. The archive under `/private/tmp/pinsight-w3-backups/` is
additional short-term protection, not a durable off-device backup.

## Acceptance For This Slice

Two accepted revisions retain different holdings, active pointer selects the
second, duplicate command is idempotent, cross-user reads fail, and a failed
acceptance leaves the prior pointer unchanged. Empty-schema and upgrade-from-main
migrations must pass. The candidate now tests broker success, broker failure
rollback, slow-broker supersession, main-read mismatch rejection, legacy upload
patch supersession, and history supersession. A disposable PostgreSQL proof
verified that refresh waits for a current-revision row lock and then publishes
matching revision and visible holdings; its project and volume were removed.
Another disposable PostgreSQL proof paused refresh after the pre-snapshot and
confirmed a competing row lock timed out; refresh then committed revision 2,
the replacement holding, and both snapshots. Its project and volume were
removed. The W3 foundation was accepted in merged PR #53. The extra immutable
metadata guard in this document is a separate follow-up candidate until its
own review and CI pass. The synthetic local database migration and backfill
above do not validate real-data operations or complete the W4/W5 upload
durability work. No deployment is implied by passing local tests.

## W5 Durable-Work Handoff

Historical design proposal below. Implemented W5 uses the four stages
`enrichment`, `prices`, `history`, `finalize`; parse/accept belong to the atomic
import command and are not separate queued stages. See
[W5_DURABLE_JOBS.md](W5_DURABLE_JOBS.md) for the current workflow and
[the stocktake](audits/W0_W7_STOCKTAKE.md) for accepted versus review-pending state.


This section fixes the cross-module contract; it does not claim the W5 schema,
queue, dispatcher or worker exists. W5 owns implementation and failure tests.

- One import job belongs to exactly one accepted revision and records non-null
  owner, portfolio and revision IDs. The unique revision ID prevents duplicate
  jobs when a confirm command is retried. A stage belongs to one job and has a
  unique `(job_id, stage_name)` identity. An outbox event belongs to one job and
  has a unique `(job_id, event_type, version)` identity.
- Stage names are `parse`, `accept`, `enrich`, `price`, `fundamentals`, `peers`,
  `history` and `quant`. `parse` and `accept` are recorded as succeeded in the
  acceptance transaction after W4 defines the canonical confirm command;
  independent later stages start queued. Unsupported optional stages must be
  explicitly skipped, never silently reported as succeeded.
- Job states are `queued`, `running`, `succeeded`, `partial`, `failed`,
  `cancelled` and `superseded`. Stage states add `retrying` and `skipped`.
  Terminal states cannot return to running. A job is succeeded only when all
  required stages succeed; partial means at least one required stage failed or
  produced incomplete data while useful results remain.
- Revision acceptance, visible holding replacement, job, stage rows and the
  pending outbox event commit together. Failure before commit leaves all five
  absent for the new revision. The event payload contains IDs and a schema
  version, never file bytes, holdings, credentials or provider responses.
- The dispatcher may deliver an event more than once. Worker claims require an
  expiring lease token, heartbeat, attempt count, bounded backoff and max
  attempts. Network calls happen outside a portfolio-row transaction. Before
  publishing each result, the worker locks the portfolio and verifies owner,
  active revision, job state and lease token in the same transaction as its
  write. A newer accepted revision supersedes the older job and blocks old
  results. Stage output is idempotent by revision, stage and source identity.
- Owner-scoped status reads return job/revision IDs, stage states, attempt counts,
  timestamps and sanitized reason codes. Existing upload/history progress
  endpoints can adapt to this read model; process-local status is not truth.
  Private data and processing must satisfy the India-only residency boundary.
- W5 must prove commit-before-dispatch crash replay, worker death during each
  stage, duplicate delivery, lease expiry, owner isolation, supersession and
  restart recovery before replacing `BackgroundTasks` or claiming durability.
