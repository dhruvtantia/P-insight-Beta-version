# Local-first product and personal acceptance — 2026-12-12

Current owner direction: minimize recurring cost while the project has no
income. First make the application dependable and useful on the owner's
computer, test it thoroughly, and then prepare access for real users. Cloud
vendor selection and provisioning are deferred. The earlier US$120–150
scenario is retained as research, not an active spending commitment.
The owner selected synthetic/anonymized portfolios for the first phase. Use
synthetic or fully fictionalized contents in the guarded W9 test profile;
removing names from otherwise real holdings alone does not make a file synthetic.

## Relationship to the existing plan

This follows the original [workable-app plan](WORKABLE_APP_EXECUTION_PLAN.md):
usable local core first, private operated service next, broader modules under
their own contracts. W0–W9 built the product foundation. The next milestone is
local product acceptance rather than immediate hosting.

Keep Next.js/React, FastAPI/SQLAlchemy, PostgreSQL, revision/source boundaries,
the durable worker and generated API contracts. These components run locally
and can later move to reviewed hosting. Vendor-specific authentication, storage,
email and operations remain explicit adapters. No rewrite or feature deletion
is required by the local-first decision.

The full feature roadmap remains. Develop prioritized modules locally, one at
a time, preserving the accepted core journey. Advanced/live/AI/broker paths
remain honestly unavailable until implemented and accepted; mocks, keys or
visible screens do not count as functional features. The owner's possible
4.99/9.99 subscriptions belong to a later paid release after the full feature
set is developed and accepted, with pricing/currency/provider choices still open.

## Ordered next steps

1. **Preserve the reviewed baseline.** W9 PR #63 remains unmerged pending its
   separate authorization. Retain its review fixes and exact-source regression
   evidence. Do not mix new local-product work into a previously tested claim.
2. **Package a convenient local application.** Provide a reliable documented
   startup/check/stop workflow, browser entry point, persistent private database
   volume, useful readiness/error messages and safe backup/restore instructions.
   Start/stop must preserve data; reset must remain explicit and separate.
   The [local app guide](LOCAL_APP.md) documents the unified frontend/API/worker/
   database lifecycle and protected backup/restore workflow on the local-product
   branch. Its acceptance evidence is separate from the reviewed W9 baseline.
3. **Owner walkthrough with synthetic or fully fictionalized data.** Exercise uploads,
   mapping/review, confirmation, processing/progress, holdings/basic summaries,
   refresh/switch, reload, export and error states. Use both owners to expose
   isolation mistakes. Log expected versus actual behavior and prioritize fixes.
4. **Repeat everyday use.** Test closing/reopening the browser, stopping and
   restarting services/computer, interrupted uploads/jobs, backup restoration,
   repeated imports and realistic allowed file sizes. Verify values against
   independent examples. Automated regression supports these walkthroughs;
   it does not replace the owner's product/UX judgment.
5. **Prepare private personal-data use only if requested.** The existing local
   profile is guarded synthetic/test mode with fixture identities. Real records
   require a separately reviewed private local profile, appropriate authentication,
   loopback-only exposure, storage/backups, accidental-reset protection and
   applicable location/privacy acceptance. Do not relabel fixtures as secure
   personal authentication or turn auth off to make the profile work.
6. **Build the next useful features locally.** Select a module and its real
   inputs, deterministic examples and acceptance cases. Preserve API/ownership
   boundaries and test adjacent modules plus the full core after relevant changes.
   Any paid/external data or AI dependency needs a separate explicit decision.
7. **Move to hosting when product acceptance and finances support it.** Revisit
   service selection using measured resource needs, re-price the smallest eligible
   setup and obtain a new spending decision. Then run protected synthetic staging,
   actual identity/email/customer lifecycle, hosted recovery/security/capacity
   checks and an explicit invited-user go/no-go. Local acceptance does not waive
   those gates or automatically authorize a public or paid release.

## Data and cost boundaries

- The selected first phase uses synthetic or fully fictionalized testing until
  the owner chooses the private personal-data path. Do not upload real statements
  to the synthetic W9 profile. Remove account/person identifiers and sensitive
  free text from reused sample structures, and replace real positions/amounts;
  renaming the file or deleting a name does not change the data boundary.
- The existing India-only data decision remains in force. Before real personal
  data is used, confirm the testing machine/location and allowed access policy;
  do not infer that local data is in India from the product's intended market.
- No AWS, Supabase, Vercel, hosted database or hosted queue is needed for the
  current synthetic local phase. It uses the existing machine and local services.
  This avoids new cloud runtime charges; it does not describe electricity,
  hardware or any separately chosen development-tool subscriptions as free.
- Keep external feeds, AI, real email, broker calls, telemetry and auto-deploy
  integrations disabled unless separately approved. A local UI can still call
  paid services if configured with their credentials, so test that boundary.
- The cloud architecture/cost documents are parked future scenarios. No cloud
  account/resource creation, deployment, domain purchase or spending is authorized
  by this local-first decision. Future cost controls include measured quotas,
  bounded concurrency, service-size/resource-count review and actual billing
  checks; alerts alone do not guarantee a hard bill cap.

## Local product acceptance checklist

- [x] Startup/check/stop is reliable and documented for the owner's machine.
- [x] Browser access, service health and persistent volumes are clear; stop is
  safe and destructive reset cannot be confused with normal startup.
- [ ] Supported synthetic CSV/XLSX journeys work through review to saved display.
- [ ] Holdings and basic totals match independent fixtures, with truthful missing
  price/source/as-of states and no fabricated live/advanced results.
- [ ] Refresh, switching, reload and repeat-safe commands preserve the right
  owner, portfolio and accepted revision.
- [ ] Interruptions recover correctly; pending/failed work has usable recovery.
- [ ] Exports and backup/restore work without leaking another owner's data.
- [ ] Desktop/mobile/keyboard workflows and errors are usable in everyday testing.
- [ ] No unexpected external traffic or hosted-service usage occurs.
- [ ] Owner feedback is recorded, important defects are fixed, and relevant
  automated regression passes on the exact final source.
- [ ] If real personal records are requested, the separate private profile and
  data-location/access safeguards are reviewed before those records are used.

These are new product-acceptance items, not a claim that W0–W9 must be rebuilt.
The current code/test foundation is retained. Hosted operations and the full
roadmap remain future deliverables with their own acceptance evidence.

The packaging checks above have [automated acceptance evidence](audits/LOCAL_APP_RELIABILITY_REVIEW.md).
The remaining walkthrough and owner-feedback items stay open for personal testing.
