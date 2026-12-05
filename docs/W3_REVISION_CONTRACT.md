# W3 Revision Contract

W3 starts from merged main `68f8282`. This document defines the revision
boundary and its staged attachment to upload commands. W2 ownership remains required.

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
closed. A read-only
`GET /api/v1/portfolios/{portfolio_id}/revisions/active` route returns the
accepted revision only to its owner; it does not replace existing portfolio
screens yet. Private computation caches use the persisted revision ID when
present and retain the timestamp fallback for legacy portfolios. The current
HTTP commands generate a new key per request; retry-stable import command IDs
remain W4 work. Broker sync and older background enrichment still lack revision
fencing. W5 will add durable jobs and outbox rows in the acceptance transaction;
this slice does not claim background-work durability or production-ready uploads.

## Legacy Backfill

Run `python -m app.commands.backfill_portfolio_revisions` from `backend/` to inspect
eligible counts. To write, rerun with `--apply --expected-count N`, where `N`
matches the dry-run result. Each portfolio commits independently; a failed
portfolio stops the command and can be retried after investigation. Only owned
portfolios with holdings and no existing revision are eligible. Ownerless rows
are left untouched for explicit ownership review, and portfolios with revisions
but no active pointer block application. The source object is explicitly marked
as a legacy database snapshot with no stored original file bytes; its digest is
of canonical serialized legacy holdings, not the original upload. Existing
holdings remain in place for old reads throughout this rollout. Pause all
portfolio writes before applying backfill until every writer is revision-aware;
broker sync and internal compatibility paths can still bypass the revision
pointer. A disposable PostgreSQL proof migrated, seeded
two synthetic portfolios, backfilled both, retained two legacy holdings, and
reported zero eligible portfolios on a second dry run.

A second disposable PostgreSQL proof accepted an authenticated upload,
refreshed it to revision 2, verified the visible holdings, deleted the
revisioned portfolio, and confirmed a staged refresh failure preserved its
prior active revision and holdings. The proof project and volume were removed.

## Acceptance For This Slice

Two accepted revisions retain different holdings, active pointer selects the
second, duplicate command is idempotent, cross-user reads fail, and a failed
acceptance leaves the prior pointer unchanged. Empty-schema and upgrade-from-main
migrations must pass. W3 is not complete until every writer and the main read
paths use revision identity, stale background work is fenced, and the backfill
is proven against the actual eligible local data.
