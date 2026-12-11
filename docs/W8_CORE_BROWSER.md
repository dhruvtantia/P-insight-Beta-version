# W8: core browser contract and implementation record

Started: 2026-12-11. Status: IN_PROGRESS. Owner: M10 / Codex.
Issue: [M10 #43](https://github.com/dhruvtantia/P-insight-Beta-version/issues/43).
Session followup: [#51](https://github.com/dhruvtantia/P-insight-Beta-version/issues/51).

## Verified baseline

Merged main `8a8e9cd91f9faab524dadae620077e61b2d12be1`, tree
`f3534e590c4817518964ba2fa072dfd58c0ed1bb`. W4 #54 → W5 #56 → W6 #57 →
W7 #58 → audit #60 → followup #61 were owner-authorized and merged in order.
Post-merge CI #127 and its downloaded source/cleanup archives passed.
The baseline was rechecked before W8: 1,817 backend, 141 frontend, 82 native
PostgreSQL and 31 root tests; lint/build/types/contracts/dependency/runtime
checks passed. The 32 existing backend warnings remain visible.

Real Chrome reproduced an anonymous visitor remaining on `/dashboard` and
mobile upload overflow: viewport 390px, document 497px, main content 150px.
Source inspection additionally found polling after terminal jobs, upload state
lost on reload and a portfolio switch that does not refresh the shared bundle.

## Contract

The local working core supports explicitly labelled synthetic sign-in, owner
isolation, file → mapping → preview → repeat-safe acceptance → durable progress
→ dashboard/holdings/allocation, portfolio switch/refresh, reload and logout.
Backend contracts remain authoritative for ownership, revisions and financial
values. `services/api.ts` is the frontend transport boundary.

Local sign-in must require both a frontend development opt-in and the backend's
existing test/development, local-identity and synthetic-only guards. Each login
gets a distinct expiring synthetic session; logout rejects that exact token.
Existing native fixture identities retain compatibility. Production must not
expose fixture credentials or the local sign-in UI. Real provider login remains
disabled until its provider/data-processing approval is explicitly configured;
its sign-out adapter must request current refresh-session revocation as well as
backend access-token rejection. Synthetic provider tests do not approve a vendor.

Private responses are fenced by the current session and selection generation.
Changing user, logging out or expiring a session clears private data and prevents
late replies from repopulating it. A failed request may retain labelled stale
data only within the same owner, mode, portfolio and revision scope.

Progress stores only bounded owner-scoped command/identifier metadata, never
source file bytes or holdings. Reload resolves the owned server job and revision.
Polling backs off, survives temporary errors and stops on every terminal state;
no elapsed timer turns processing into success. Retry/cancel use durable server
commands and retain uncertain retry identity. Deferred direct routes and sidebar
links are gated before their components can issue requests.

Desktop and mobile core screens must have labelled controls, keyboard access,
focus handling, usable navigation and table overflow contained within the page.
The browser suite uses a fresh disposable PostgreSQL database, real API/worker,
local synthetic sessions and golden CSV/XLSX inputs; fault fixtures are explicit.

## Ordered steps and checks

1. Session and transport: retain failing auth/logout/late-response tests; add
   local session lifecycle and gated provider adapter; test backend isolation,
   expiry, rejection, logout failure and clean production configuration.
2. Shared selection: fence list/core requests, refresh after mutations and use
   one authoritative portfolio/revision source; test fast changes and failures.
3. Durable upload/progress: preserve accepted IDs, recover after reload, use one
   backoff poller, retain repeat-safe commands and show honest terminal states;
   test lost responses, retry/cancel and foreign/stale IDs.
4. Core shell: gate deferred routes/actions, implement responsive navigation,
   labels/focus/table containment and empty/loading/error/partial/retry states.
5. Browser acceptance: run the real desktop/mobile CSV/XLSX journey, reload
   while queued, switch/refresh/logout, cross-user/stale-response and network
   faults; inspect screenshots and run accessibility checks.
6. Regression and publication: run the complete W0–W7 gate, frontend/tooling/
   contracts/build/security checks and W8 browser suite on clean committed
   source. Open a draft PR and verify exact-head CI/report source and cleanup.

W8 implementation completion is separate from owner-authorized attachment.
W9's full release/operations/fault rehearsal, hosted India-only arrangements,
customer data, purchases and deployment retain their existing scope.

## Results

Implementation and final evidence will be recorded here as each step passes.
