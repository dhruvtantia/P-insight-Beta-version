# Project stocktake and path to launch — 2026-12-12

**Current priority:** [local-first product/personal acceptance](LOCAL_FIRST_PERSONAL_ACCEPTANCE.md)
with minimal recurring cost. Cloud vendor selection, setup and spending are
deferred; the hosting material below is a parked future scenario, not the next
authorized action. Existing architecture and feature plans are retained.

Deployment preparation is now documented in the
[architecture and operating-cost proposal](INDIA_DEPLOYMENT_PROPOSAL.md),
[India data-flow review](INDIA_DATA_FLOW_REVIEW.md) and
[staging acceptance checklist](STAGING_ACCEPTANCE_CHECKLIST.md).
These remain proposals; no hosted resources or customer-data access are created.

W0–W8 are merged. W9's local working-core implementation is in
[draft PR #63](https://github.com/dhruvtantia/P-insight-Beta-version/pull/63);
its review corrections and current exact-head checks belong to
[the review record](audits/W9_REVIEW_RECORD.md) and that PR. W9 is not merged.
Completing this sequence establishes a tested local core, not a complete public
product or an operated customer service. No new product module starts during
this review/stocktake.

## What is available

| Area | Current state | Next acceptance |
| --- | --- | --- |
| Identity and private data | Synthetic browser sessions, owner-scoped portfolios/files/jobs, stale-session fences | Actual approved-provider invitations, login/logout/recovery, mail and multi-tab lifecycle |
| Import and portfolio core | CSV/XLSX review/confirmation, persistent revisions, durable worker, safe refresh/switch, truthful holdings/basic summaries | Owner walkthrough, representative supported synthetic fixtures, then hosted acceptance |
| Reliability | PostgreSQL crash/outage/concurrency drills and desktop/mobile browser regressions | Repeat drills on the selected hosted infrastructure, with load and cost measurements |
| Account lifecycle | Real synthetic private export/deletion, expiry/retention and quarantine erasure reconciliation | Production-capable provider/storage/retention adapter; current fulfillment guard intentionally rejects staging/production |
| Operations | Local Compose profiles and CI | Approved India service profile, controlled migrations/deployments, secrets, backups, alerts, rollback/support |
| Full roadmap | AI/chat, brokers, billing, news, screeners, advanced analytics and other deferred modules are not accepted by W0–W9 | Separate module contracts, integrations and tests after the private core |

The initial release remains **invited/private uploaded INR Indian-equity/ETF
portfolios**, under [CORE_RELEASE](CORE_RELEASE.md). It does not require every
optional roadmap module, unrestricted signup, payments or a paid market feed.
Uploaded prices must remain labeled as uploaded; enabling live data later needs
appropriate rights, coverage, timestamps, quotas and separate acceptance.

## Local walkthrough

No Supabase or Vercel account is needed to test locally. Use synthetic data only.
The pinned Python/Node/pnpm tools and Docker are needed; this machine already
has the tools used for the full local checks.

```sh
# Repository root, using the locked backend Python interpreter:
python scripts/local_release.py up
python scripts/local_release.py check
# Separate terminal in frontend/ using the pinned Node/pnpm versions:
NEXT_PUBLIC_API_URL=http://127.0.0.1:58009 NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED=true pnpm dev --hostname 127.0.0.1 --port 3009
```

Open `http://127.0.0.1:3009/login`. Select a synthetic account; inspect the
dashboard/holdings, upload a supported synthetic CSV/XLSX, review and confirm,
reload/switch portfolios, inspect processing/retry states, then export from
Account and privacy. Use the second account to check isolation. Test deletion
last: it is irreversible within that synthetic dataset and reseeding cannot
resurrect it. Stop retains the volume; destructive reset requires its explicit
confirmation flag. The [evidence README](evidence/lwc-2026-12-11/README.md)
contains the complete commands and fault matrix. These commands describe how
to run it; the PR/handoff records whether the interactive services are currently up.

## External services and integration order

| Role | Candidate and integration point | Required before connection/use |
| --- | --- | --- |
| Identity / managed PostgreSQL | Supabase is already the browser SDK/JWT adapter candidate; SQLAlchemy/Alembic own app data via FastAPI | Approve provider/residency profile; separate staging/production projects, least-privilege DB roles, migration and private-schema/RLS review. The browser must not receive database/admin secrets or gain direct access to application tables. |
| Frontend hosting | Vercel can host Next.js; an India-hosted container is also a candidate | Review private requests, caching/logging/failover and exact runtime compatibility; no assumption that choosing Mumbai proves every data flow stays in India. |
| API and durable worker | Long-running Python/container compute with PostgreSQL-backed queue/outbox | A reviewed India-region runtime, resource limits, worker health/supervision, private networking, secrets, restart/rollback and billing controls. Supabase Auth/DB plus a frontend alone does not operate these processes. |
| Private files and exports | PostgreSQL-backed local source/export storage already exists; regional private object storage is a possible later adapter | Retention, authorization, bounds, backups and restore tested; no public bucket/CDN for portfolio data. Do not add object storage merely to complete a vendor checklist. |
| Invitation/recovery email | Approved SMTP provider and verified sender domain | Mail transport/residency review, SPF/DKIM/DMARC, allowed callbacks, invitation/recovery delivery, expired-link and signed-out browser tests |
| Delivery and operations | Existing GitHub CI plus approved hosting/monitoring | Effective required checks/reviews and deployment protection, runtime secrets, sanitized alerts/logs, backup/restore reconciliation, incident owner and measured capacity/cost |

Connect **synthetic staging first**, after W9 review and a concrete infrastructure
profile is approved. Configure identity/JWKS/redirects and DB roles/migrations;
deploy the API and independently supervised worker; connect the frontend/API
origin and CORS; then test the full external two-user journey, account lifecycle,
mail, interruption, restore and rollback. Only after those gates and owner
acceptance should an invited real-data pilot begin. There is no reliable go-live
date yet: vendor fit, access, production lifecycle work and hosted drills remain.

## Current provider evidence

Checked against official documentation on 2026-12-12; recheck at provisioning.

- Supabase offers an exact Mumbai project region (`ap-south-1`), rather than
  requiring a broad region group. Its FAQ says database/Auth/Storage origin and
  backups are regional, but identifies out-of-region support, operational
  telemetry/logs and possible global CDN handling. This is an unresolved fit
  question for our stricter India-only requirement, not automatic approval.
  [Regions](https://supabase.com/docs/guides/platform/regions),
  [residency FAQ](https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq).
- Vercel lists Mumbai `bom1`, but uses a global network and defaults Functions
  to US `iad1`. Its platform manages Node minor/patch versions, while this repo
  pins an exact Node patch. An approved deployment profile or regional container
  alternative must resolve these differences before private-data hosting.
  [Regions](https://vercel.com/docs/regions),
  [Node versions](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions).
- Vercel now documents several background-compute options, including beta
  Daemons. Do not assume ordinary frontend Functions replace this repo's durable
  worker, or that a new beta's region/runtime/health/pricing fits without review.
  [Background compute](https://vercel.com/kb/guide/background-workers-on-vercel).
- Supabase's default SMTP is limited to project-team recipients and is not a
  production mail service. Configure an approved custom SMTP transport for
  invitations and recovery before customer use.
  [SMTP documentation](https://supabase.com/docs/guides/auth/auth-smtp).

## What the owner needs to provide

1. Walk through the local version and record product/UX acceptance and any
   mismatches; confirm the initial invited pilot users and supported file cases.
2. Identify existing organization-owned Supabase/Vercel/cloud accounts, GitHub
   admin access and domain/DNS access. Use account invitations and managed secret
   entry; do not send passwords or service keys in chat.
3. Review the concrete hosting/data-flow proposal and complete monthly quote
   against the existing US$120–150 planning envelope. Account creation, billing
   and individual purchases remain explicit decisions, not assumed here.
4. Approve retention/deletion/support expectations and the selected identity/mail
   and data providers after the India-only boundary is demonstrated. An actual
   vendor exception or changed data boundary needs an owner decision.
5. Authorize W9 merge after review and give explicit go/no-go for synthetic
   staging, then separately for an invited real-data release after hosted tests.

Remaining license/notices and repository-admin controls retain their own gates.
Do not turn optional integrations into prerequisites for the smaller uploaded
core, or treat unimplemented customer/operations obligations as optional.
