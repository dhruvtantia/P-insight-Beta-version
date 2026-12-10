# Local Foundation: Start Here

Authority: [execution tracker #47](https://github.com/dhruvtantia/P-insight-Beta-version/issues/47)
and [workable plan](WORKABLE_APP_EXECUTION_PLAN.md). This guide describes the
synthetic local identity runtime, not a deployed customer application.

## Prerequisites And Runtime Contract

Docker Desktop with Compose v2; Python 3.12.13 for host checks. Containers use
Python 3.12.13 and hash-checked requirements from the repository. PostgreSQL 16
is the database family. Images are pulled from public registries; image digests
must be captured for release acceptance, not inferred from mutable tags.
Frontend remains Node 24.19.0 / pnpm 11.15.1, as pinned in repository metadata.
No hosted account or production credential is needed. Synthetic data only.

From the repository root:

```sh
python3 scripts/local_runtime.py up
python3 scripts/local_runtime.py check
python3 scripts/local_runtime.py stop
```

`up` builds the image, starts the database, migrates it, seeds fixtures, then
starts API and the durable W5 worker separately (default provider mode: offline). `check` proves repeat seeding and
database/worker restart. API readiness is at http://localhost:58000/readiness.
This is a diagnostic endpoint, NOT the web application. No login UI yet.

Docker Desktop shows the `pinsight-w1-local` project. The database has no host
port. Only the API binds to localhost. Database and worker use an internal network;
the API also has a bridge network for host access. This is not a complete egress
firewall. Auth requires a local synthetic fixture token and no provider keys
belong here.

To delete ONLY this project's synthetic database, explicitly run:

```sh
python3 scripts/local_runtime.py reset --confirm-delete-synthetic-data
```

Never use global Docker prune or delete unrelated volumes. Do not give this
reserved Compose project name to any real-data stack.

## Environment Boundaries

`compose.w1.yml` is the complete executable local environment example:

- Database: development-only user/password/database, internal network and named volume.
- API: test environment, authentication ON, migration bootstrap OFF, localhost port.
- Worker: same database/guard settings, independent process and readiness.
- Local identity: `identity.invalid` is deliberately unreachable. With
  `LOCAL_IDENTITY_ENABLED=true` in this synthetic-only Compose project, use
  `Authorization: Bearer local-fixture-1` or `local-fixture-2` to exercise the
  two seeded accounts. These fixed tokens are not secrets or customer login.
  Missing and unknown tokens receive 401. Staging/production reject this mode.
  Do not disable auth to simulate login.
- Account boundary: authenticated users can request export, deletion or
  recovery through `/api/v1/account/requests/{kind}` and inspect only their
  own pending requests. No export, deletion or email delivery happens yet.
  `/api/v1/account/logout` rejects that exact access token in the backend;
  a future real-login UI must also sign out the provider refresh session.
  Synthetic fixture tokens remain rejected after logout until this disposable
  database is reset. Never use this flow with customer data.
- Region: `local-synthetic` is required by the launcher. It is NOT an India-residency
  claim; actual customer data still requires India-only infrastructure later.
- Market data: `LIVE_API_ENABLED=false` blocks Yahoo, FMP and NewsAPI calls
  through uploaded and live provider paths, including upload enrichment and
  history/quant pre-warm. Missing observations remain unavailable; no price,
  fundamentals or benchmark data is fabricated to fill the gap.
- Frontend: existing `frontend/.env.local.example`; when connecting later use
  `NEXT_PUBLIC_API_URL=http://localhost:58000`. Never put secrets in browser variables.
- Queue: none selected. Redis is not needed for W1 and is not started here.

The W1 worker is a runtime readiness host, NOT an enrichment processor. It returns
`enrichment_enabled: false`. W5 must replace this with tested durable execution
before uploads can claim restart recovery. No new upload route behavior is enabled.

## Repeatable Gate

Create a fresh backend test environment using the locked files:

```sh
python3.12 -m venv .venv-w1
.venv-w1/bin/python -m pip --isolated install --require-hashes --no-deps -r backend/requirements-bootstrap.txt
.venv-w1/bin/python -m pip --isolated install --require-hashes --no-deps --no-build-isolation -r backend/requirements-dev-lock.txt
.venv-w1/bin/python -m pip check
.venv-w1/bin/python scripts/check_workable_core.py --stage w1
```

Run `up` first. The W1 gate runs full backend tests, lint and Docker runtime checks.
Timestamped `.local-reports/` JSON contains statuses, commit and dirty flag, not
raw logs, tokens or test inputs. A failure is nonzero. The default `--stage core`
deliberately fails until W2-W9 acceptance exists; never rename a W1 pass as a core pass.
Frontend/build/security/license checks remain mandatory in PR CI, not replaced by this
W1-scoped local gate. A green local gate is not permission to merge or deploy.
