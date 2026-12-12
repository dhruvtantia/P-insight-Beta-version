# W8: core browser contract and implementation record

Started: 2026-12-11. Status: MERGED / post-merge CI_VERIFIED through PR #62. Owner: M10 / Codex.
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
An uncertain enrichment retry also retains its owner/portfolio/revision-scoped
command before sending it. Its recovery control remains available after reload
even when the original job is no longer current; replay recovers the accepted run.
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

- Session loop: seven new backend cases failed before the adapter existed;
  210 focused identity/account cases then passed. Real Chrome verified anonymous
  redirect, login, reload, backend token rejection on logout and a fresh login
  for the same user. Transport tests cover delayed JSON/multipart replies,
  stale 401s, provider sign-out and independent backend/provider failures.
- Selection loop: a real browser reproduced W8FIRST remaining absent after
  switching from W8SECOND. The shared provider and scoped bundle now pass that
  regression. Accepted portfolio/revision selection comes from one server list;
  outstanding prior requests cannot publish into a newer selection.
- Progress loop: refresh originally omitted revision/job IDs from its response.
  The failing receipt test and 65 adjacent import/session cases now pass with
  additive acknowledgement fields. Upload/refresh share one wizard; bounded
  owner-scoped retry metadata survives reload without storing source bytes.
  Five terminal states stop polling; retry retains its uncertain command key.
- Shell loop: the 390px browser now reports document/main widths of 390px.
  Contrast failures in hints, gain/loss and sector badges were repaired. The
  mobile preview additionally exposed a keyboard-inaccessible scroll region;
  core table containers now have labels and keyboard focus.
- The real PostgreSQL/API/worker browser suite passed all 18 desktop/mobile
  cases, with no retries. It caught and repaired a late progress read that could
  override a user's navigation. It also covers returning from an earlier saved
  import to a newer unconfirmed command, then recovering its exact receipt.
- All 157 frontend checks, strict lint (zero warnings), production build/types,
  generated API contract comparison, dependency advisory gate (zero advisories)
  and 31 root tooling checks passed. The production browser smoke rejected three
  anonymous private routes, exposed no synthetic controls and made no private or
  provider requests; no runtime exception occurred. Mobile upload/holdings
  screenshots were inspected and WCAG A/AA automated checks passed.
- Final acceptance is repeated on clean committed source. The linked M10 issue
  and draft PR record its exact head, full W0–W8 regression and CI artifacts.
  Reports carry the tested tree, source cleanliness, executed counts, screenshot
  digests and disposable process/database cleanup. Browser services use a source
  copy so Next's generated declarations cannot alter the reviewed checkout.
- The first full backend run exposed three exact build-contract expectations
  that needed the pinned browser override, larger backend CI budget and explicit
  W8 artifact names. Those expectations now cover the additions without relaxing
  immutable actions, frozen installation or artifact allowlists; all 41 adjacent
  build/runtime checks passed before the full regression was repeated.
- The subsequent clean-source run passed all backend/native checks but its
  browser status observer hit one `ECONNRESET` (17/18 cases passed); exact-head
  Linux CI passed all 18. The observer's idempotent GET now permits one bounded
  transport-reset retry with a five-second request timeout. HTTP failures and
  terminal/ownership assertions remain strict; whole-test retries remain zero.
- Final review added the accepted-retry/lost-reply/reload case. The old UI could
  hide Retry once the original job became non-current. Both new persistence tests
  and the real desktop/mobile regression reproduced that gap before the fix.
  Retry keys now persist in a bounded owner/portfolio/revision scope; an explicit
  recovery control replays the same command. Logout clears the metadata, storage
  failures are labelled and an older acknowledgement cannot clear a newer key.
- Local native acceptance also exposed an early database-startup failure. A
  controlled probe proved that the image's temporary Unix-socket server could
  report ready before its TCP interface existed. All W4–W8/audit waiters now use
  one TCP readiness helper and W1's container healthcheck uses TCP as well.
  W4 retains a delayed-bootstrap protocol regression; all 20 focused W4 checks
  passed. The final native total is 83 (20/24/16/15/8), including that new check.

## Reproduce

Use the repository's pinned Python environment, Node `.node-version` and pnpm
version; install locked backend development dependencies and run
`pnpm install --frozen-lockfile` from `frontend`. Docker must be available.

```sh
# From the repository root, using the activated backend Python environment:
python scripts/local_runtime.py up
python scripts/check_workable_core.py --stage w8

# Browser-only acceptance (its database and runtime are disposable):
python scripts/check_w8_browser.py

# From frontend:
pnpm run test:w8-state
pnpm run check:api-types
```

The browser runner installs no packages. Run `pnpm exec playwright install
--with-deps chromium` first, or use an already installed Chrome with
`PINSIGHT_BROWSER_CHANNEL=chrome`. The runner requires all 18 cases, no uncaught
browser exceptions and no outbound non-local requests. `CI=true` requires clean
tracked source; `PINSIGHT_EXPECTED_COMMIT` binds the full 40-character source SHA.
Raw fault logs stay ignored locally; CI retains only allowlisted sanitized JSON
and four synthetic PNGs. `python scripts/local_runtime.py stop` retains W1 data.

For interactive synthetic use, point `NEXT_PUBLIC_API_URL` at W1's
`http://127.0.0.1:58000`, set `NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED=true` and run
`pnpm dev`. Both backend and frontend guards are required. Login tokens last one
hour; source bytes and holdings are never stored by the progress/session adapter.
Customer-provider activation remains gated; W9 local rehearsal evidence is in
[evidence/lwc-2026-12-11/README.md](evidence/lwc-2026-12-11/README.md).


## Reviewed attachment

PR #62 merged at `c2a31dfea46775474bf8961a9858988adb4d4b03`, tree
`490ac44a769ee093077b16eff09b38cc2c33e5e7`. Four review repairs and failing-before
proof are in [the review record](audits/W8_REVIEW_RECORD.md). Reviewed CI #134,
merged CI #135 and the full clean local merged gate passed 1,832 backend, 161
frontend, 83 PostgreSQL, 18 browser and 31 tooling tests. Downloaded source,
cleanup and screenshot hashes were verified; history scan covered 198 commits
with zero findings. W9's candidate repeats this browser/ownership regression.
