# India-only deployment data-flow review — 2026-12-12

Status: **DESIGN REVIEW ONLY; all live configuration evidence remains pending**.
Authority: [DATA_RESIDENCY](DATA_RESIDENCY.md). Architecture and source references:
[deployment proposal](INDIA_DEPLOYMENT_PROPOSAL.md). No real portfolio data was
accessed or sent to research tools while preparing this review.

## Boundary and inspected implementation

The requirement follows uploads, holdings, derived values, private identifiers,
jobs, temporary files, exports, backups and portfolio-bearing diagnostics.
Public application code/assets and non-portfolio billing/control-plane metadata
are a different class. Avoid customer identity in resource names, tags, DNS,
artifact names, URLs sent to third parties and support requests.

Reviewed code baseline: `7657abd6bd248c77d117de5392d7536558a435cf`.
Inspected [runtime guards](../backend/app/core/config.py),
[JWT verifier](../backend/app/core/auth.py),
[worker](../backend/app/jobs_worker.py),
[account effects](../backend/app/services/account_fulfillment.py),
[browser transport](../frontend/src/services/api.ts),
[Supabase initialization](../frontend/src/lib/supabaseClient.ts),
[root layout](../frontend/src/app/layout.tsx) and external-URL declarations in
frontend/backend application source. The current layout has no external font
integration; live-provider code declares FMP/NewsAPI and other adapters that
must remain disabled. A source scan alone cannot prove deployed network behavior.

W9 fulfillment and the local entrypoints deliberately refuse hosted use. The
current verifier expects Supabase-specific issuer/audience/role claims; it is
not an accepted Cognito adapter. Those are explicit implementation gates.

## Data-flow register

| Flow | Data / destination | Required design control | Evidence before real-data use |
| --- | --- | --- | --- |
| Browser → application | Credentials/session and portfolio requests → Mumbai proxy/API | Approved access location; TLS terminates at regional Caddy, no global proxy/CDN; same-origin API; exact HTTPS/CORS and private responses `no-store` | Region/IP/config readback and two-user browser/network capture with synthetic sentinels |
| Browser → identity | Email, credentials, tokens → Cognito User Pool regional API | Minimal identity attributes; exact Mumbai client/issuer; custom application UI; no managed-login/custom-domain/social path until reviewed | Actual endpoints, token/JWKS claims, refresh/logout/recovery and regional traces |
| Identity → email | Recipient and short-lived security code/link → SES Mumbai → mailbox | Explicit Mumbai SES identity and region; security messages only; no portfolio records/attachments; no tracking/global endpoints | Sender settings, MIME inspection, sandbox exit/delivery and recipient-policy acceptance |
| API → database | Owner, sources, revisions, holdings, commands/jobs → private PostgreSQL in Mumbai | Encrypted $30-or-higher eligible plan; private endpoint; verify-full TLS; runtime/migration roles separated; bounded pools | Actual engine/encryption/private-mode/TLS/role readback and managed-role migration/concurrency tests |
| API/worker temporary work | Uploaded/expanded files, parser inputs, bounded child results → regional memory or encrypted private disk | Read-only roots; private writable mounts/TMPDIR; no core dumps or unencrypted swap; subprocess limits and cleanup | Mount/encryption inspection, canary disk scan, process-kill and storage-exhaustion tests |
| Worker → jobs/observations | Durable leases/outbox/stages/results → same regional private DB | Existing ownership/revision/lease fencing; separate supervised process; offline provider mode initially | Accepted imports survive restart/outage and stale workers cannot publish |
| API → export download | Owner ZIP → authenticated regional API → browser | Existing owner-only read, bounded content, private/no-store headers and expiry/GC; no public signed CDN URL | Foreign 404, expired 410, late-session download fence, largest allowed file on throttled mobile link |
| DB → recovery storage | Snapshot/logical backup including source bytes → private Mumbai recovery targets | Region-bound backup/restore; private encrypted S3; no foreign replicas, cross-region copy or customer-data backup into staging | Actual destinations, retention/version inventory, isolated restore with original source hashes |
| Deletion → erasure journal | Minimal durable deletion intent/tombstone → independent private Mumbai store | Publish durable journal before claiming completed deletion; append-only worker permissions, protected versions and separate restore reader | Journal failure cannot produce false completion; restore fails closed if latest journal cannot be established |
| Restore → application | Quarantined historical DB + latest erasure journal → fresh regional recovery DB | No exposure until newer erasures/provider disablement are reconciled; preserve surviving owners; never restore real records into ordinary staging | Pre-erasure backup drill, disabled-user rejection and exact other-owner reconciliation |
| Runtime → diagnostics | Route-template/status/aggregate metrics and minimal private audit → regional logs | Scrub bodies, files, query strings, tokens and customer IDs; bounded retention; no foreign Sentry/APM/session replay | Synthetic sentinel search across stdout, logs, tracing, alerts and CI; actual regional log destinations |
| CI/build → deployment | Source, locks, image digests, synthetic reports → GitHub/registry/host | No production records, DB credentials, real screenshots or raw exports in CI; build without runtime secrets; controlled manual regional promotion | Artifact/secret scan, exact tested digest, required checks and protected release evidence |
| DNS/TLS/public assets | Public hostnames/code/cert validation → public infrastructure | No customer identifiers in names or certificate subjects; no private payload to DNS/cert providers; runtime telemetry disabled | DNS/cert configuration and build/runtime outbound inventory |
| Data/AI/broker adapters | Potential symbols/holdings/context → external vendors | All deferred/external feeds off; egress restricted to approved regional endpoints; no automatic offshore fallback | Feature/API rejection and outbound-denial tests, including direct URLs and job stages |
| Support/developer access | Potential private records → operator tools/workstation | Production access only under the approved India access policy; sanitized diagnostics; no real data in chat, GitHub or developer machines | Named operator, approved location/access path and audit review |

All rows require live proof; none is marked accepted solely from a region menu.
Database-backed source/export storage remains authoritative, so DB backup must
include binary source content. The S3 proposal is for recovery and the independent
erasure journal, not a silent replacement of the current source-storage adapter.

## Network and deployment policy

- Region-bound resources use `ap-south-1`. Exact regional service endpoints,
  certificate validation and IAM region/resource constraints are required.
  General `*.amazonaws.com` access is not an adequate regional allowlist. Use
  regional STS/credential endpoints; inspect redirects and fallback behavior.
- The public application ingress is HTTPS to Caddy. Database, worker probes,
  secret services and operator diagnostics have no public application listener.
  An IP/access allowlist protects synthetic staging in addition to app auth;
  CORS does not supply access protection. ACME validation may expose only its
  public challenge/hostname, never an authenticated application path.
- Separate staging/production accounts, identity pools, secrets, credentials,
  buckets and database targets. Only synthetic fixtures enter staging.
  Production backup restoration uses a quarantined production recovery target.
- Runtime containers have deny-by-default outbound policy with reviewed
  regional destinations. Deployment/build fetches public code separately from
  the private runtime. Disable Next telemetry, foreign tracing/crash upload,
  remote session replay and unreviewed external images/analytics.
- Keep customer data off a global CDN and Next private-data caches/ISR.
  Private HTML/API responses must not be cached across owners; test the actual
  proxy and framework settings. Use regionally served static assets initially.
- Lightsail instance service-role limitations need a credential bootstrap
  design. The proposed Roles Anywhere certificates are workload-specific,
  narrowly trusted and rotated/revocable; the issuing private CA must be kept
  separate from the app host. Account support and bootstrap procedures require
  owner review. Broad permanent keys or an unquoted paid CA are not fallbacks.

## Retention and recovery proposal

These are proposed technical policies, not legal approval:

- Originals and portfolio records remain private while referenced by the
  account/revisions, within approved storage quotas. Deletion removes their
  attributable active copies; accepted exports expire after 24 hours.
- Minimal request/audit metadata uses W9's local 30-day rule as a proposal for
  hosted review. Identity tombstones and minimal erasure journal remain until
  an approved provider retention policy replaces that technical safeguard.
- Use managed database recovery for the documented seven-day window. Add a
  reviewed regional logical-backup schedule and a verified manual rollback
  snapshot; measure all retained/current/noncurrent object and snapshot bytes.
  Start with at most 25 GB of independent backup/journal storage in the cost
  assumptions, not an unlimited archive.
- Set explicit current/noncurrent version expiration for backups after the
  policy is approved. Do not expire the latest necessary erasure journal or
  the only verified recovery copy just to meet a storage allowance. Storage
  forecasts trigger an operator decision or tighter ingestion quota.
- General recovery targets: RPO ≤15 minutes, RTO ≤4 hours during approved
  operator coverage. Prove actual restorable timestamps and measured drills.
  Completion of deletion cannot rely on that general RPO: the independent
  journal must make acknowledged erasures durable across an older DB restore.

The local restore helper currently uses a supplied newer ledger in a synthetic
quarantine drill. Production journal durability, access control, freshness,
failure/retry and vendor lifecycle are **remaining work**, not delivered by W9.

## Provider findings and policy decisions

**AWS Mumbai is the preferred candidate, conditionally.** AWS describes
customer-controlled regional content storage, with service-initiated and legal
exceptions, while account/resource metadata is treated separately. This supports
a controlled regional design; it does not establish absolute jurisdiction or
physical-network guarantees. Review selected service terms, operational access,
logs and actual configuration before any real data. Keep PII out of tags/names.

**Supabase remains unapproved for this boundary.** Its Mumbai project option
covers primary data, but its residency FAQ identifies external operational logs,
support and possible global CDN handling. Published prices or SDK compatibility
do not resolve the linked-identifier/logging boundary. Written controls/evidence
or an explicit owner policy decision would be needed before choosing it.

**Vercel remains unapproved for private traffic.** Mumbai compute does not
establish the full ingress/cache/log path. Automatic Node patch management also
differs from the repo's exact runtime contract. Public-code hosting and private
data handling must be assessed separately if this candidate is revisited.

Before setup/real-data approval, resolve these explicit owner decisions:

1. Does approved security email permit account addresses/codes to reach the
   recipient's chosen mailbox, which may have overseas storage? Regional SES
   cannot establish that mailbox's location. No portfolio data or exports go
   by email. If this exception is unacceptable, select and verify another
   identity/delivery policy before real users.
2. Are user-directed exports and browser access permitted outside India? Until
   decided, real-data access is limited to the approved Indian client/operator
   boundary; do not infer permission from travel or account ownership.
3. Who can inspect production records, from where, during what coverage hours?
   Provider support receives sanitized cases; actual private-data access needs
   a documented approval/process. This development session is not an approved
   production-data access path.
4. Approve retention, irreversible deletion/provider effects and disaster
   recovery targets, including handling old backup copies and the journal.

An unresolved material flow blocks **real-data pilot acceptance**. Synthetic
staging may validate configuration and transport with no real portfolios, under
its own explicit provisioning approval. Neither owner approval nor a region
selector substitutes for the required technical proof.
