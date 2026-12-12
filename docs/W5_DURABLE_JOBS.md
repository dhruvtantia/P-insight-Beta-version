# W5 durable jobs contract

Status: MERGED and post-merge CI_VERIFIED through PR #56; the reviewed
W4–W7/audit stack is part of main, including W8 merge
`c2a31dfea46775474bf8961a9858988adb4d4b03`. Post-merge CI #135 passed, and the
W9 candidate repeats the full regression. Earlier draft checkpoints below are
historical. Current evidence: [W9 rehearsal](evidence/lwc-2026-12-11/README.md).

The queue is PostgreSQL-backed, with an atomic transactional outbox. No hosted
queue, Redis dependency, purchase or real customer data is introduced. Worker
execution is a separate process and never runs in FastAPI BackgroundTasks.

Acceptance creates one owned job, four ordered stages (enrichment, prices,
history, finalize) and an outbox event in the revision transaction. Dispatch is
an idempotent database handoff; a dispatched event cannot lose its queued job.
Stage computation occurs outside transactions. Publication locks owner,
portfolio, job and stage in that order and checks current revision, run, lease
token and unexpired database-clock deadline before every persistent effect.

State transitions:

- queued -> running -> succeeded/partial, or retrying -> running;
- exhausted execution/lease attempts -> failed;
- explicit cancellation -> cancelled; replaced revision/run -> superseded;
- terminal runs never resume. Explicit, bounded manual retry creates a new run
  with its own idempotency key; old terminal records remain historical.

Heartbeats extend leases only for the current token/revision/run. Expired work
is recovered with bounded attempts/backoff. Duplicate delivery cannot repeat a
committed stage or duplicate observations/history. Worker/API restart does not
erase queue, stage, outcome or history-status records. Cancellation and source
deletion fence in-flight workers. Previously accepted holdings/source survive
provider failure, cancellation and exhausted attempts.

Default execution is offline and reports unavailable provider stages honestly.
File metadata reconciliation is supported; live provider normalization,
rights and financial methodology remain W6/W7. A strictly guarded synthetic
adapter supplies deterministic labelled observations for fault/restart tests.
No missing live observation is invented or treated as a successful provider call.

Status exposes owned job/revision IDs, stage states/counts, bounded safe reason
codes, timestamps and attempts. Lease tokens/provider payloads are private.
Existing portfolio status fields remain compatibility projections. UI polls
durable status and offers owner-scoped cancellation and repeat-safe retry.

Acceptance must exercise empty/prior-schema migration, atomic job/outbox
rollback, API death before dispatch, worker death at every stage, heartbeat
expiry, duplicate dispatch/publication, cancellation, retry exhaustion,
supersession, ownership, source deletion and earlier W0-W4 regression gates.
This stage does not authorize merge, deployment or live provider operation.

## Runtime and API

Migrate with `alembic upgrade head` before starting API or worker. Run
`python -m app.jobs_worker` independently. The existing isolated Compose launcher
now runs this worker with schema/loop readiness. Default provider mode is
offline; `LIVE_API_ENABLED` does not override the worker's adapter boundary.

Validated `JOB_*` settings bound leases, heartbeat interval, stage deadline,
poll interval, attempts, manual runs, backoff and result bytes. Child processes
have independent wall deadlines and bounded IPC; Linux also enforces memory/CPU
limits and termination on parent death. Computation receives immutable accepted
payloads and has no publication callback. Each queue transaction locks one
candidate/owner, preventing lock inversion across competing workers.

The migration recovers only current pending W4 imports whose saved receipt
explicitly promised enrichment. Disabled imports and legacy snapshots remain
unqueued. Refresh clears derived history and supersedes nonterminal work in the
same revision transaction. Manual retry creates a new bounded run and clears
old derived history; historical receipts remain. History/benchmark reads select
observations from the latest run of the current owned revision. Publication
commits a stage and all its effects together, or rolls all of them back.

Public APIs under `/api/v1/upload`:

- `GET /jobs/{job_id}` returns owned progress, attempts, timestamps and safe reasons.
- `POST /jobs/{job_id}/cancel` is idempotent.
- `POST /jobs/{job_id}/retry` accepts `{"command_id":"stable-client-id"}` and
  returns the same new run when a response is lost and that command is repeated.
- `/v2/status/{portfolio_id}` and `/status?portfolio_id=...` include the latest
  current-revision job while preserving legacy holding-count fields.

Upload and portfolio Sources views show durable progress and permitted
cancel/retry actions. Queued acceptance is distinct from running work. Retry
commands survive uncertain responses. Unowned auth-disabled compatibility
imports never claim an owned durable job.

## Repeatable evidence

Run from the repository root with the locked backend Python:

```text
python scripts/check_workable_core.py --stage w5
python scripts/check_w5_jobs.py
python scripts/local_runtime.py up
python scripts/local_runtime.py check
python scripts/check_local_identity.py
```

The W5 gate runs CI-scoped Ruff, all backend tests, the unchanged W4 PostgreSQL
import rehearsal and W5's real API/worker crash matrix. The latter kills workers
before/after publication and during computation of every stage, checks child
lifetime, competing heartbeats, recovery, repeated delivery, rollback, bounded
retry/cancel, supersession, isolation, deletion and restart-persistent history.
It removes its own synthetic databases/processes. CI retains only the sanitized
`.local-reports/w5.json` in a separate artifact with source/cleanup identity.
Frontend type-check, lint, build and `test:upload-asset-class` remain required.
Live provider normalization/rights, financial read models and complete browser
journeys remain W6, W7 and W8 respectively; no merge or deployment is implied.


## Local completion evidence — 2026-12-10

The clean committed implementation `ed43f940039da17957631a8529110e8793f8a121`
passed the full W5 gate: **1,665 backend tests**, CI-scoped Ruff, all **18 W4**
PostgreSQL import checks and all **24 W5** PostgreSQL process/crash checks.
There are 32 existing-schema/Alembic deprecation warnings (the new migration
rehearsal invokes that existing Alembic warning five additional times).
Both native reports confirm tracked source stayed unchanged, with tested tree
`90a2346e61d3f738054dbe453bf19730993eec45`; all proof databases/processes were removed.

Pinned Node 24.19.0/pnpm 11.15.1 passed production build/type checking, lint and
all 120 frontend regression checks, including 16 upload/job UI/request checks.
Three existing hook warnings remain; W5 adds none. Fourteen root license-tooling
checks also pass. W1's real worker readiness, repeat seed, database/worker restart
and database-outage checks pass; the two-account W2 identity rehearsal passes.
Generated API contracts and whitespace checks are current. CI additionally
verifies Linux child/resource guards, dependencies, security and migration/startup
on the exact PR head; its links and outcomes belong on the PR to avoid stale SHA
claims in this file. No merge, hosted release or live provider operation is implied.


Follow-up restart hardening rechecks the current attempt budget before claiming
a waiting retry. Lowering that budget across a worker restart fails the run
without executing an extra attempt. All 44 focused job contracts pass; the PR
records the final full-suite count and source identity after this additional case.
