# Deployment architecture and operating budget — 2026-12-12

Status: **proposal for owner review; not provisioned or approved for real data**.
**Latest direction:** defer cloud vendor selection and setup while completing
[local-first personal/product acceptance](LOCAL_FIRST_PERSONAL_ACCEPTANCE.md).
The owner wants minimal recurring cost before income; this estimate is a parked
future scenario and requires a new budget decision before hosting.
This preserves [CORE_RELEASE](CORE_RELEASE.md) and the
[India-only boundary](DATA_RESIDENCY.md). It does not authorize a W9 merge,
spending, account creation or customer access.

## Recommendation and assumptions

Use an AWS Mumbai (`ap-south-1`) container deployment for the initial invited
private core. Keep Next.js/React, FastAPI/SQLAlchemy, PostgreSQL and the separately
operated durable worker. Prefer regional Cognito User Pools for identity,
subject to an explicit adapter review. Cognito is not configuration-compatible
with our existing Supabase SDK/JWT verifier.

The owner accepts a planning baseline of **25 invited users and about five
simultaneously active users**, with one application server and tested recovery.
This is a load-test target, not measured production capacity. More users and
stronger availability remain planned growth requirements.

The US$120–150/month envelope is an **operating-cost ceiling**, not a user
subscription or spending target. The pilot is unpaid. Possible 4.99/9.99 monthly
subscriptions follow the full feature set in a separate paid-release phase;
price currency, payment processing and entitlements remain undecided.

Initial scope is saved uploaded INR Indian-equity/ETF portfolios. Live feeds,
AI, brokers, billing and other deferred routes stay unavailable until accepted.
No paid data/AI service is needed for uploaded-price core acceptance.

## Proposed topology

```mermaid
flowchart TD
    U[Approved pilot browser] -->|HTTPS| P
    U -->|regional identity API| C
    subgraph M[Production account: Mumbai ap-south-1]
        P[Caddy TLS and access controls]
        P --> N[Next.js production container]
        P -->|same-origin API| A[FastAPI container]
        A --> D[Private encrypted managed PostgreSQL 16]
        W[Independent durable worker container] --> D
        A -->|JWKS| C[Cognito regional API and JWKS]
        W -->|reviewed provider effects| C
        C --> E[SES Mumbai: security email only]
        W --> J[Private S3: erasure journal]
        D -->|regional backup process| B[Private regional backups]
        A --> L[Sanitized regional health and audit evidence]
        W --> L
    end
    subgraph S[Separate staging account: Mumbai]
        T[4 GB staging host: proxy, app, worker, synthetic PostgreSQL]
        TC[Separate Cognito pool, secrets and synthetic backup bucket]
        T --> TC
    end
    G[GitHub: source, CI and synthetic artifacts] -->|approved code artifact only| T
    T -->|verified image digest and manual promotion| N
    E -.-> R[Recipient mailbox: explicit policy decision]
```

All private storage/processing targets are regional. The diagram is a design,
not evidence that every live request or provider support operation meets the
boundary. [The data-flow review](INDIA_DATA_FLOW_REVIEW.md) records unresolved
mailbox, support, operator-access and provider-term questions.

## Components and isolation

| Component | Pilot design | Operational boundary |
| --- | --- | --- |
| Application host | Lightsail Linux/Unix public-IPv4 8 GB / 2 vCPU / 160 GB bundle | One Mumbai host; separate proxy, Next, API and worker containers; supervised restart and bounded resources |
| Production database | Lightsail managed PostgreSQL 16, encrypted Standard 2 GB / 80 GB plan | Private mode, certificate/hostname-verified TLS, least-privilege API/worker roles and separate migration role; no public database access |
| Worker and queue | Existing worker and PostgreSQL jobs/outbox | Independently supervised process; initially one processing loop; no API-owned background execution |
| Original files and exports | Existing private database-backed source blobs and bounded export artifacts | No new file-storage adapter for the core path; owner authorization and 24-hour export expiry remain mandatory |
| Private host writes | Dedicated encrypted 8 GB attached disk per app/staging host | Put permitted temporary files, private logs, certificates/secrets and staging database data here; read-only container roots; disable core dumps and unencrypted swap |
| Authentication | Separate Cognito User Pools and public app clients for staging/production | Invitations only; regional API/custom application UI; no social federation or managed/custom-domain login flow until separately reviewed |
| Transactional mail | SES Mumbai, explicit regional sender | Invitation/recovery/security messages; no holdings, files or exports; disable tracking, global endpoints and unreviewed add-ons |
| Backup and erasure journal | Private S3 in Mumbai plus managed database recovery | Separate write/read/restore permissions; no cross-region replication; independent erasure journal required before deletion can be reported complete |
| Staging | Separate AWS account, 4 GB host and encrypted disk | Synthetic data and separate identity/secrets only; local PostgreSQL 16 by default; temporary separate managed database for provider-specific tests |
| Delivery | Existing exact-source CI, regional image registry and controlled manual promotion | Build/test artifacts contain code and synthetic fixtures only; production secrets and database output stay out of global CI |

Do not assume root-disk encryption. The attached private disk is explicitly
costed and its encryption/mounts must be verified. Existing upload limits are
10 MiB, 10,000 rows and two concurrent parser admissions; the deployment must
retain or tighten those guards. Container/host limits and database connection
pools require measured tuning. Start with a single API process and worker loop,
then verify the five-active-user target before increasing concurrency.

Staging cannot connect to production's private database: the accounts, pools,
credentials and storage are separate. At pilot launch, staging uses synthetic
PostgreSQL on its own host. Keeping a second managed database always running
would add US$30/month before reserve and exceed the recommended envelope.
Never reuse a synthetic staging database or identity pool as production.

## Identity and runtime work before deployment

1. Implement a provider adapter validating Cognito's exact issuer, signing
   algorithm/JWKS, app client, token type, lifetime and required authorization
   claims. Map a verified principal into the existing ownership boundary. Keep
   the existing Supabase verifier strict; do not weaken it to accept a different
   token shape. Review subject/issuer separation and migration compatibility.
2. Implement and test actual invitation, password change/recovery, refresh,
   revocation and multi-tab lifecycle. Use regional User Pool APIs with the
   application's UI. Cognito custom-domain login uses global infrastructure and
   is outside this proposed path. Configure SES's source identity explicitly in
   Mumbai; supported alternate regions must not become a fallback.
3. Add production-capable account fulfillment, provider disable/deletion and
   retention policy. Preserve the local-only guard in W9 until the new mode has
   its own contract. Make deletion completion contingent on a durable independent
   erasure journal; restore must obtain that journal before exposure.
4. Build dedicated hosted images/entrypoints with Python 3.12.13, Node 24.19.0,
   pnpm 11.15.1, frozen/hash-locked dependencies and reviewed image digests.
   `app.local_runtime` intentionally rejects hosted environments; do not deploy
   the local Compose/Dockerfile by disabling its safety checks. Add a hosted
   worker heartbeat/readiness mechanism rather than treating a PID as health.
5. Bind the API under the same application origin, allow only exact HTTPS
   origins, and make the feature profile explicit: core/upload on, local
   identity/debug/docs/legacy frontier/external providers and deferred features
   off. Retain honest offline/partial valuation behavior.

Lightsail does not provide ordinary instance service roles. The proposed
credential path is scoped temporary roles through IAM Roles Anywhere and an
operator-managed private CA, with distinct certificates/policies for backup,
fulfillment and deployment. Verify its Mumbai endpoint, bootstrap, rotation and
revocation before adopting it. Do not enable paid AWS Private CA by default or
substitute broad permanent access keys. If this credential path is unsuitable,
re-cost an EC2 instance-profile design and return the revised proposal.

## Operating costs

Published rates checked **2026-12-12**, USD/month. Figures use full-month
on-demand bundles, without introductory credits or annual compute commitments.
Variable lines are **planning allowances**, not provider quotes or hard caps.
India/INR billing is the working assumption from the owner; legal billing details,
the provider's exchange treatment and actual taxes remain to be confirmed.

| Item | Monthly USD | Basis |
| --- | ---: | --- |
| Production 8 GB application host | 44.00 | Published IPv4 Linux bundle |
| Encrypted 2 GB managed PostgreSQL | 30.00 | Published Standard plan; 80 GB disk, 100 GB transfer |
| Separate 4 GB synthetic staging host | 24.00 | Published IPv4 Linux bundle; staging database runs locally here |
| Two encrypted 8 GB private disks | 1.60 | 16 GB × published $0.10/GB-month |
| Manual snapshot allowance | 4.00 | 80 GB-month × published $0.05; automatic DB recovery is separate |
| Regional S3 backup/journal allowance | 1.50 | Verified Mumbai unit rates with a bounded storage/request allowance; measure retained versions |
| Cognito identity | 0.00 | Direct-user Essentials/Lite free tier, under 10,000 MAUs across the eligible organization; no Plus, SMS or M2M billing |
| Security email | 0.16 | 1,000 outbound recipients at SES Essentials $0.16/1,000; attachments/tracking/add-ons excluded |
| Public DNS | 0.54 | One Standard zone $0.50 plus 100,000 standard queries $0.04; no private user data in names |
| Regional metrics/alert allowance | 4.00 | Verified Mumbai metric/alarm/log rates with a small bounded usage allowance |
| Secrets/registry allowance | 4.00 | Verified Mumbai secret/image rates with bounded counts; additional features require a quote |
| Domain allowance | 2.00 | Amortized $24/year placeholder; domain/TLD not selected or quoted |
| Usage/transient-test contingency | 5.00 | Requests, bounded egress, temporary restore/managed-staging tests; not indefinite extra servers |
| **Before tax/FX reserve** | **120.80** | Published bases plus allowances |
| **Provisional 20% tax/FX reserve** | **24.16** | Planning reserve, not a tax calculation |
| **Pilot planning total** | **144.96** | Approximately $145; $5.04 below the $150 ceiling |

The [JSON cost model](../deploy/india/cost-model.json) distinguishes published
rates and allowances and provides arithmetic for each phase.

The [regional price evidence](../deploy/india/regional-price-evidence.json)
records current AWS publication/rate IDs for Mumbai. Example allowance checks:
S3 Standard 25 GB at $0.025/GB-month, 10,000 PUTs at $0.000005 each and 100,000
GETs at $0.0000004 total $0.715 before other usage. Five custom metrics at $0.30,
six standard alarms at $0.10, 1 GB log ingestion at $0.67 and 1 GB-month retention
at $0.03 total $2.80, leaving room within $4 for bounded requests/notifications.
Five stored secrets at $0.40, 50,000 secret API requests at $0.000005 and 10 GB
of ECR standard image storage at $0.10 total $3.25. Remaining allowance is small;
extra keys, image signing/scanning, retained versions or paid features must be
rechecked. These examples are usage assumptions, not fixed-price bundles.

Use staging first: **$54/month** with a synthetic local database, or **$90/month**
if a separate encrypted managed staging database stays active for the month,
including the same provisional reserve. Provider-specific managed database,
TLS/role and restore tests are required even when the local staging database is
the normal economical configuration. The pilot total replaces that staging
managed database with a fresh production database and adds production compute;
it does not count two continuously operating managed databases.

Assume up to 25 pilot identities, about five simultaneous active users, small
portfolio files within existing limits, up to 1,000 security emails/month,
under 100,000 billable DNS queries, bounded backup retention and no heavy
external feeds. Apply per-owner request/storage/export quotas before launch.
These cost assumptions do not prove capacity; measure database traffic,
retained exports, storage growth, CPU credits, memory and latency. Mumbai's VM
transfer allowance is half the headline bundle allowance: budget 2.5 TB on the
8 GB host and 2 TB on the 4 GB host, not 5/4 TB. Keep private database traffic
and user quotas far below their metered allowances.

Budget gate: confirm all regional allowance lines and the actual INR/tax/FX
checkout total before creation. Increase neither service size nor spend
silently. Alerts at 80/90/100% of a $125 pre-tax planning ceiling are early
signals, not spend enforcement. Keep a cross-service ledger including domain
and bank fees; freeze unapproved provisioning and escalate an adverse forecast.
Never delete customer data automatically to save money.

Stopping ordinary Lightsail instances/databases does **not** end their charges.
Releasing disposable synthetic resources requires a reviewed teardown preserving
required evidence; attached disks, snapshots and other resources need separate
accounting. The domain may require an annual upfront payment: its first-month
cash charge is different from its monthly amortization and needs a quote.
Development/on-call labor, future AI/feed licenses, payment processing and paid
support plans are outside these cloud-service amounts. No additional purchase
is implicitly approved.

## Availability and growth

The pilot has one application host and a Standard database. Container restart
and tested restore are provided by the design; automatic application/AZ
failover and a contractual uptime SLA are not. The owner has accepted this
planning baseline, subject to the staging evidence and named operational owner.

Proposed recovery targets are RPO ≤15 minutes for general database recovery
and RTO ≤4 hours within agreed operator coverage. They must be measured against
the actual managed recovery window and exercised runbook. Acknowledged erasures
require an independent durable journal; the general RPO must not permit an
erased account to be exposed after restore. Regional disaster recovery is
operator-controlled and stays in India; a second Indian region would require
a separately reviewed design and cost.

| Trigger / next improvement | Published incremental base | Consequence |
| --- | ---: | --- |
| CPU/memory headroom fails measured workload | 16 GB host $84 instead of $44: +$40/month | About $193 including the present reserve; improves capacity, not host redundancy |
| Database automatic AZ failover is required | Encrypted 2 GB HA $60 instead of $30: +$30/month | About $181 with reserve; application host is still a single point of failure |
| Application and database failover both required | Another 8 GB host +$44, load balancer +$18, database HA +$30, extra disk/monitoring | Roughly $255–270/month under similar assumptions; re-quote and prove multi-instance/session/job correctness |
| Significant adoption or more integrations | Separate worker capacity, revised quotas and measured managed-service profile | Re-cost before raising limits; consider EC2/ECS/RDS with native workload roles |

Do not attach user-count promises to a VM size. Scale based on measured p95
latency, queue age, CPU-credit balance, memory, DB connections/storage and
recovery needs. Paid subscriptions later require separate unit economics,
entitlement/payment tests, tax/pricing decisions and a paid-release rehearsal.

## Alternatives and owner decisions before setup

Supabase Pro currently starts at $25/month (first project included, extra
projects from $10); Vercel Pro has a $20/month platform fee including one paid
seat and usage credit, with additional usage/seats/add-ons. Those prices do not
operate our Python worker or prove complete India-only handling. Supabase's
documented external operational logging/support/CDN paths and Vercel's global
request path/managed Node patches remain unresolved for this boundary. Preserve
those candidates if written evidence or an explicit policy decision resolves
the gaps; do not silently treat Mumbai selection as approval.

Before any setup, the owner needs to:

1. Review this AWS Mumbai recommendation and explicitly approve the provider
   choice, the Cognito adapter work and the staged cost envelope. Confirm the
   actual INR invoice/tax/FX treatment in the legal account's checkout; the 20%
   reserve is provisional.
2. Identify the organization/person who owns billing and root recovery. Provide
   an existing AWS organization/account if one has been created since the last
   checkpoint, otherwise authorize organization-owned staging/production account
   setup. Owner enters billing/KYC details and enables MFA. Access uses named
   invitations/federated roles; passwords, private keys and access keys do not
   go into chat.
3. Select an existing domain or approve the actual registration quote, plus
   DNS access, sender address and support contact. Confirm security-email and
   user-directed-export policy where a recipient's device/mailbox may be outside
   the controlled Indian server boundary.
4. Name an operator and recovery contact, their coverage and allowed real-data
   access location. Confirm retention, backup, deletion/erasure-ledger policy and
   the initial recovery targets. Production data must stay out of this development
   workspace, chat, GitHub and foreign support/debugging tools.
5. Authorize W9's reviewed merge separately; provide GitHub admin access to
   enforce the approved required-check policy and protected promotion. The
   latest read-only check found main unprotected; green CI is not enforcement.
6. Accept the local product walkthrough, then authorize **synthetic staging**.
   Real-data pilot approval follows the completed checklist; it is not bundled
   with account or staging approval.

The next engineering work is the hosted runtime/authentication/fulfillment and
non-provisioning infrastructure implementation, with focused failing tests and
full W0–W9 regression. Then create only the approved synthetic staging resources,
run the [acceptance checklist](STAGING_ACCEPTANCE_CHECKLIST.md), record actual
cost/region/version evidence and seek a pilot go/no-go. No public/paid release
or calendar launch date is established by this proposal.

## Official sources

Checked 2026-12-12. Published information is distinct from actual account,
region/blueprint availability, configuration and contract acceptance.

- [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/): compute, encrypted DB plans, block disks, snapshots and transfer caveat.
- [Lightsail bundle specifications](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html).
- [Database engine choices](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-choosing-a-database.html): PostgreSQL 16; verify the actual Mumbai blueprint. The general database FAQ contains an older engine list and is not the version authority.
- [Private database access and recovery](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-databases.html): private mode and seven-day automatic recovery; read back actual settings.
- [Database TLS](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-connecting-to-postgres-database-using-ssl.html).
- [Attached-disk encryption](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-faq-block-storage.html).
- [Billing while stopped](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html).
- [Cognito pricing](https://aws.amazon.com/cognito/pricing/): direct-user free tier; email/SMS and other modes are separate.
- [Cognito email region options](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-email.html): Mumbai can use Mumbai or listed alternate regions; select Mumbai explicitly.
- [Cognito data protection](https://docs.aws.amazon.com/cognito/latest/developerguide/data-protection.html).
- [SES pricing](https://aws.amazon.com/ses/pricing/): current Essentials $0.16/1,000; à-la-carte $0.10 is an explicit alternative, not the assumed new-account default.
- [Route 53 pricing](https://aws.amazon.com/route53/pricing/).
- [Selected regional price publications](../deploy/india/regional-price-evidence.json): Mumbai S3, CloudWatch, Secrets Manager and ECR unit rates, with current versioned source URLs.
- [AWS content and regional controls](https://aws.amazon.com/compliance/data-privacy-faq/): account/resource metadata and service-initiated/legal exceptions are distinct from customer content.
- [Lightsail service-role limits](https://docs.aws.amazon.com/lightsail/latest/userguide/security_iam_service-with-iam.html), [IAM Roles Anywhere](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/introduction.html), [service price and CA distinction](https://aws.amazon.com/about-aws/whats-new/2023/12/iam-roles-anywhere-additional-aws-regions/).
- [Supabase pricing](https://supabase.com/pricing), [residency FAQ](https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq).
- [Vercel Pro](https://vercel.com/docs/plans/pro-plan), [regions](https://vercel.com/docs/regions), [Node version policy](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions).
