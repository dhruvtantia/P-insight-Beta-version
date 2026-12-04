# W3 Revision Contract

W3 starts from merged main `68f8282`. This document defines the revision
boundary before it is attached to upload commands. W2 ownership remains required.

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
  unchanged. Revisions are append-only through the repository API.
- A concurrent source-digest uniqueness conflict aborts the whole caller
  transaction; the command layer must retry from a fresh session. No nested
  savepoint may commit source metadata independently of revision acceptance.

## Ownership And Attachment

Every revision read requires both `user_id` and `portfolio_id`; a guessed ID
returns no row. The acceptance API is internal, not an upload endpoint. Existing
upload and refresh routes remain on the legacy path until later W3 work proves
backfill, active-revision reads, and compatibility against old data. Private
computation caches use the persisted revision ID when present and retain the
timestamp fallback for legacy portfolios. W5 will add
durable jobs and outbox rows in the same acceptance transaction; this slice does
not claim background-work durability or usable customer uploads.

## Acceptance For This Slice

Two accepted revisions retain different holdings, active pointer selects the
second, duplicate command is idempotent, cross-user reads fail, and a failed
acceptance leaves the prior pointer unchanged. Empty-schema and upgrade-from-main
migrations must pass. W3 is not complete until legacy data is backfilled and the
actual upload/read paths use the revision identity.
