# Broker connection and portfolio import

**Planning decision, 15 December 2026** · P-Insight · India

The next product demonstration should start with an empty P-Insight account.
The owner selects a broker, signs in on the broker's site, returns to a
reconciled holdings preview and sees a useful dashboard without choosing a file.
The owner can refresh, reconnect and disconnect. No trade, transfer, pledge or
other brokerage account change is part of this product.

**Current result** — Zerodha is first. The [isolated local comparison](ZERODHA_PREVIEW.md)
implements the synthetic path for steps 1–4. Owner eligibility and a live
comparison are still open. No broker has passed a live test. No price or partner
agreement has been accepted. The W9 profile stays offline and synthetic. This
plan moves connections ahead of the older [R8 sequence](WORKABLE_APP_EXECUTION_PLAN.md).
Keep uploads optional and record the reported failures for later investigation.

## What the user will see

1. **Connect a broker** is the primary action on the first screen. An existing
   user can also open **Connections → Add account**. The broker picker shows
   only connections available for holdings in that environment. No empty
   portfolio, API key, file upload or account-number entry is required.
2. **Choose the broker and review access.** Show the purpose, fields requested,
   who processes them, how long the data will be kept, refresh rules and how to
   remove the connection. Allow cancellation. Bind the attempt to the signed-in
   P-Insight owner. On first use, complete the minimum P-Insight account step
   inline if the broker cannot provide an approved sign-in identity.
3. **Sign in with the broker.** Open the provider's official sign-in and consent
   flow. Only the broker handles passwords, PINs, OTPs and two-factor challenges.
   On return, P-Insight shows the verified broker and masked account. If the
   wrong account was used, the user can cancel and start again.
4. **Review your portfolio.** Automatically fetch the holdings. Show the source
   time, counts, quantities, costs, prices, unresolved items and exclusions.
   Give a plain-language reason for each discrepancy. Show a clear empty state
   for a verified empty account. If the response is incomplete, offer retry
   and keep the last good portfolio available.
5. **Save and view dashboard.** First import creates a separate broker portfolio.
   Refresh shows additions, changes and removals before replacement. Users see
   a holdings table, top holdings by value, portfolio weights and an allocation
   chart tied to the same saved version. Show the price timestamp and coverage.
   Missing sectors go into **Unclassified**. If no sector is known, offer
   allocation by holding and explain why sector analysis is unavailable.
6. **Return and refresh.** Show last successful import, last attempt and
   **Refresh now**, **Reconnect**, **Disconnect** and **Remove imported data**.
   Expired access prompts the user to sign in again. A valid saved portfolio
   remains readable with its date when retention is permitted. Broker downtime
   must never prevent access to unrelated portfolios or account controls.

### Broker sign-in and P-Insight identity

Broker authorization allows a specific data request. A P-Insight account owns
the saved portfolios across brokers and survives a disconnected broker. We
should make this a single guided experience while keeping those roles separate.

Offer **Continue with [broker]** as the sole P-Insight login only where the
provider permits that use and supplies a verified, stable account identity with
appropriate sign-in assurance. Map a verified provider and account identifier to
one owner. For an unknown identity, enroll explicitly with a recovery method.
Require fresh proof of the existing P-Insight account before linking a second
broker. Never auto-merge on a matching email, phone, name or PAN. Provide an
independent way back in before the last sign-in method can be removed.
Without that assurance, label the action **Connect [broker]** and retain
P-Insight sign-in. An OAuth access token alone never opens a P-Insight session.

## Which integration to prove first

Use the broker the owner can actually test. If the owner has Zerodha and
the India-only conditions are met, use Kite Connect Personal for the first
private comparison. In parallel, establish whether smallcase Gateway can
serve the multi-user product. If Gateway is already approved, affordable and
offers the owner's broker, prove that one route first and avoid a second build.
If neither is available, do the eligibility check for the owner's broker before
building any provider-specific UI.

| Candidate | Evidence checked on 15 December 2026 | Decision |
| --- | --- | --- |
| Zerodha direct | [Personal setup](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/how-do-i-sign-up-for-kite-connect) documents free holdings access and localhost testing. [Kite login](https://kite.trade/docs/connect/v3/user/) uses a short-lived request token and server exchange. Ordinary access expires at 6 a.m. the following day and can end earlier. | Personal proof if eligible. Treat the credential as potentially trade-capable. Only enable the approved read calls in our code. The free plan excludes live and historical market feeds. [Terms](https://kite.trade/terms/) limit territory, content use, redistribution and virtual trading. Confirm storage, analytics and [multi-user permission](https://kite.trade/forum/discussion/14984/eligibility-criteria-required-for-multi-user-login-support) separately. |
| smallcase Gateway | The [holdings import guide](https://developers.gateway.smallcase.com/docs/holdings-import) and [broker matrix](https://developers.gateway.smallcase.com/docs/broker-feature-map) overlap on Zerodha, Angel One, Dhan, Upstox, 5paisa, HDFC Sky, IIFL, Motilal Oswal, Fisdom and Trustline. The matrix also marks Paytm Money. [Setup](https://developers.gateway.smallcase.com/docs/getting-started) requires onboarding, keys and an approved web origin. | First multi-broker candidate. Confirm the exact holdings feature and partner eligibility for each broker, including Paytm Money. Gateway stores a snapshot. Require location, retention, removal and cost answers first. Most refreshes require another user login. Check the snapshot date even where a longer session is offered. |
| Groww | [Groww's API](https://groww.in/trade-api/docs/curl) documents a subscription and user-generated API credentials. [Holdings](https://groww.in/trade-api/docs/curl/portfolio) are documented. The current Gateway matrix does not mark holdings import for Groww. | High-priority coverage gap. Obtain an approved hosted third-party flow or another verified route. Do not ask customers to paste keys or generate tokens for us. |
| Upstox direct | [Hosted authorization](https://upstox.com/developer/api-documentation/authentication/) exists. The [usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/) says new Business API onboarding is paused and restricts market-data redistribution. | Keep direct multi-user work on hold. Verify whether an existing Gateway arrangement can cover this use. |
| FYERS and ICICI Direct | FYERS documents [third-party authorization](https://support.fyers.in/portal/en/kb/articles/how-does-the-authentication-and-login-flow-work-for-user-apps-on-fyers) and [non-trading apps](https://support.fyers.in/portal/en/kb/articles/what-are-the-different-types-of-api-apps-and-how-do-i-use-them). [ICICI Breeze](https://api.icicidirect.com/breezeapi/documents/index.html) documents login and portfolio holdings. | Direct candidates where Gateway coverage is missing. Verify third-party permission, actual holdings scope, refresh and commercial terms independently. Prefer broker-enforced read-only grants. |
| Kotak Neo, HDFC Securities, Axis Direct, SBI Securities and other requested brokers | The [feature matrix](https://docs.google.com/spreadsheets/d/1mR9dzucqNyy3d82tuj4VZETnWy7iC64YnP9ZHcYmlWk/edit) distinguishes order support from holdings import. HDFC Sky and HDFC Securities are separate entries. | Keep a separate row per exact product. Confirm a direct or partner route before promising coverage. Re-rank by intended users and available testers. |

The Account Aggregator ecosystem is a later alternative for consolidated data
if direct coverage is limited. It uses a different consent journey and has
[regulated participant requirements](https://sahamati.org.in/providers/).
Establish eligibility or a permitted arrangement separately.

### Questions for a broker or gateway before committing funds

> We are evaluating a portfolio dashboard for Indian investors. We need users
> to authorize access on your site so we can retrieve their own delivery
> equities and ETFs, reconcile them, display weights and charts, and refresh on
> demand. No order placement or transfers are required. Can you confirm the
> following for a private pilot and a later paid, multi-user product?
>
> 1. Are you onboarding this use case? What entity, approvals or agreements are
>    required? Can we use a verified identity for sign-in or only link accounts?
> 2. Which brokers and account types currently support holdings import? Can
>    trading permissions be excluded? Are test logins and localhost redirects
>    available for the holdings flow? Can you supply a sample response?
> 3. Which fields cover unsettled shares, pledged shares, margin funding, ETFs,
>    corporate actions, missing costs, quote timestamps and transaction history?
>    When is reauthorization required? What limits and revocation APIs apply?
> 4. May we store snapshots and display derived analytics, price-based charts,
>    history and exports to the account owner? What rules apply to deletion,
>    backups, future simulations and aggregate displays across accounts?
> 5. Where are authentication, snapshots, logs, diagnostics, backups and
>    support access handled? Can all portfolio-bearing processing and storage
>    remain in India, including subprocessors?
> 6. Please quote setup, minimum monthly charge, per-user, per-link, per-refresh,
>    retry and overage fees in INR including applicable taxes. Include a test
>    account and a 25-user pilot with five concurrent users. Can we disable
>    overages and cap spend?

This is a draft for later use. No inquiry has been sent. Until a quote is
approved, use local synthetic development with no new paid infrastructure.
For comparison, one daily manual refresh per active user over 30 days would
mean 750 refreshes for 25 users before initial links and retries. Get both
that quote and a lighter four-refresh-per-user case of 100 refreshes per month.

## Ordered implementation and proof

| Step | Work | Evidence needed to move on |
| --- | --- | --- |
| 1. Establish access | Name one test broker and one account holder. Check eligibility, data location, callback, fields, costs and use rights. Decide whether the first demonstration can use provider test data or a separate private account. | A dated decision for that exact route. If blocked, give the reason and try the next eligible route before building more screens. |
| 2. Prove the round trip | Build the smallest sign-in → consent → return → verified account → read holdings → preview flow. Exercise the same code with fictional data first. Use an authorized provider environment as early as possible. Keep the first live comparison in memory with no saved raw response. | Observe the real provider returning the expected masked account and compare its holdings with the broker's own screen. A test environment proves only that environment. A simulated callback never counts as live success. |
| 3. Reconcile the data | Implement one broker-specific mapping into the common records below. Compare every row against the provider, including price and quantity definitions, settlement and omissions. | Every returned row is accounted for. Show excluded instruments and unexplained differences. Block replacement on incomplete data. Capture only synthetic regression examples. |
| 4. Save a safe portfolio | Where retention is allowed, create a dedicated broker portfolio and publish each validated version in one transaction. Bind refresh to the verified account and the previous version. | First connection works with zero portfolios. A second click, delayed callback or retry creates no duplicate. Failure midway preserves the prior version. Reload and restart reproduce the accepted values. |
| 5. Make analytics visible | Connect the accepted version to the existing dashboard, holdings and allocation pages. Add connection status, source times, comparison totals, actionable errors and refresh controls. | The owner checks a desktop and mobile dashboard against independent arithmetic and the same broker snapshot. Charts agree with the table. No initial file upload is needed. |
| 6. Prove repeat use | Exercise the next trading day, cancellation, expiry, revocation, failed refresh, reconnect, account switching, disconnect, removal, export and restore. | Reconnect to the same account works. Another account cannot replace it. Two P-Insight users remain isolated. Revoked access stays revoked after a restore. Existing app checks remain green. |
| 7. Add a second broker | Feed a second approved connector through the same flow, then offer account-by-account and combined views. | The same security held at two brokers retains both source rows and appears once in the combined view with the correct total. A broken connector leaves the other account intact. |
| 8. Expand coverage | Repeat the proof per broker and account type. Add a new data category only after its own comparison. Seek a hosted pilot decision only after the earlier results and written terms. | Publish a dated coverage table with limitations, supported data, refresh method and last verified status. Only enable brokers that have passed their own tests in the intended environment. |

**First checkpoint for the owner** — Use one account to compare the broker
screen and P-Insight preview side by side. Report broker, environment, result,
row counts, unexplained differences, missing fields and reconnect behavior.
If this fails, fix that flow before building further integrations. Keep exact
balances, credentials and screenshots of real accounts out of chat and Git.

## Technical handoff

### Existing implementation

- The [core route list](../frontend/src/lib/coreRoutes.ts) omits brokers,
  simulation and watchlist. The [broker page](../frontend/src/app/brokers/page.tsx)
  returns 404. [Local Compose](../compose.w9.yml) disables broker access and
  keeps app services on an internal network. [Zerodha](../backend/app/connectors/zerodha.py)
  is a placeholder. Merely changing the feature flag cannot connect an account.
- [Current requests](../backend/app/schemas/broker.py) accept arbitrary config
  and a client-supplied account ID. [BrokerService](../backend/app/services/broker_service.py)
  requires an existing portfolio, serializes config, and can mark the source
  as broker at connection time. Replace this live path. Keep the old routes
  inaccessible to real accounts. Support a user-owned connection before a
  portfolio exists, and create a broker portfolio only on accepted import.
- Reuse [versioned acceptance](W3_REVISION_CONTRACT.md), [source labels](DATA_PROVENANCE_CONTRACT.md),
  the durable worker, and the [dashboard](../frontend/src/app/dashboard/page.tsx).
  The [read model](../backend/app/services/portfolio_read_model.py) currently
  indexes projections by ticker. [Holding](../backend/app/models/portfolio.py)
  currently requires a cost, and [HoldingBase](../backend/app/schemas/portfolio.py)
  requires positive cost. Resolve those conflicts before accepting unknown
  costs or same-symbol instruments. Preserve the existing upload contract.
- The [file reader](../backend/app/services/upload_file_utils.py) accepts CSV
  and one-sheet XLSX. PDF, legacy XLS and multi-sheet workbooks are outside
  this path. The owner's CSV and Excel failures remain unresolved. Existing
  test files do not establish support for these particular exports. The
  [top-holdings chart](../frontend/src/components/charts/TopHoldingsChart.tsx)
  filters missing or nonpositive valuations, so a valid set of holdings may
  have nothing to plot. Add an explicit explanation in the broker dashboard.

### Connection and import design

1. Add an owner-scoped connection, single-use authorization attempt, consent
   record and sync run with a unique command ID. Track provider, verified
   opaque account key, status, last attempt, last success, snapshot time,
   permissions, expiry, generation and secret reference separately. Enforce
   uniqueness at the database boundary. Keep multiple accounts at the same
   broker distinct. Block an account already bound to a different owner.
2. Start with an authenticated request containing a broker identifier from a
   fixed allowlist. Create a short-lived, unpredictable attempt bound to
   provider, user, browser and exact callback. For Kite use its supported
   return parameters and exchange the one-time token server-side. For Gateway
   create a holdings-import transaction on the server, launch its SDK and
   verify transaction, intent, account and result server-side. Treat browser
   success messages as hints. Verify any webhook and reject repeats. Use the
   provider's documented protections, including PKCE where supported.
3. Reject expired, replayed, cancelled or mismatched attempts. Scrub callback
   query strings from access logs, errors, referrers and analytics. Redirect to
   a clean URL. A callback must survive the broker round trip without relying
   on a bearer header being present on the browser redirect. Recheck the
   signed-in owner before attaching data. No broker keys or durable bearer
   tokens in browser storage, config JSON, exports, screenshots or job payloads.
4. Keep W9 unchanged. For the first real test use a separate private profile
   with real access control, isolated storage and an India-based test path
   verified against [the residency decision](DATA_RESIDENCY.md). Permit only
   approved broker destinations and operations. Isolate any broad credential
   from the app and worker behind the narrow connector. No order, transfer or
   pledge functions. Use memory-only tokens for the initial proof. If storage
   is needed later, use encrypted secret storage with keys outside backups.
5. Return a preview with counts, coverage and a version identifier. On
   confirmation check owner, link generation, snapshot, content digest and
   expected current version in one transaction. Prevent any concurrent sync
   or delayed worker from publishing after unlink, erasure or a newer import.
   On failure preserve the last successful version and the last success time.
   Skip unnecessary replacements on identical data, but record the check.
6. Prefer user-initiated refresh. Retry temporary network errors with a cap
   and backoff, respect provider rate limits and stop on expired authorization.
   After an ambiguous token exchange, restart consent when required. Disable
   synchronization immediately on disconnect, revoke where supported, destroy
   local credentials and explain any broker-side step. Separate retention of
   past data from access. On restore require reauthorization and reconcile
   newer deletions before any worker restarts. Update [export and erasure
   policies](../backend/app/services/account_fulfillment.py) for every new
   table. Never reactivate a backed-up broker credential.

### Data and calculation checks

Start with delivery equities and supported ETFs in INR. Include the provider,
account reference, instrument identifier, ISIN where available, instrument
type, exchange, symbol, total owned units, settlement and pledge breakdown,
average cost and its status, price and its timestamp, currency and snapshot
time. Track the time we fetched the data separately from its source date.
Use decimal arithmetic. Store only data we have permission to retain.

- Follow each broker's [holdings definitions](https://kite.trade/docs/connect/v3/portfolio/)
  and [Gateway's known exceptions](https://developers.gateway.smallcase.com/page/holdings-import-v2-known-data-discrepancy).
  Check whether pending or pledged units are already included. Never add all
  quantity fields together, or count a basket and its constituent shares twice.
  Keep open positions and margin-funded quantities separate until reconciled.
- Resolve identity across exchanges using verified identifiers. Do not guess
  a missing ISIN, append an NSE suffix to every symbol or merge on ticker alone.
  Preserve per-account records. Flag duplicate routes to the same demat account
  before consolidation. Manual portfolios are excluded from combined broker
  totals by default to avoid double-counting.
- Verify completeness across all pages and account segments. Treat unexpected
  emptiness, a large unexplained drop, unknown instruments, duplicate pages,
  stale snapshots and changed response schemas as review states. An empty
  response cannot automatically wipe a populated portfolio. Show unresolved
  rows and the specific action needed. An account with no holdings is valid.
- Missing cost means unavailable cost and gain for that row. Missing price
  means a partial valuation, with counts and coverage visible. Never invent a
  zero or use purchase cost as today's price. Weights are based on valued
  holdings only and labeled accordingly. If none can be valued, show quantities
  and explain why the chart is unavailable. Compare valuations using matching
  timestamps and price sources. Explain rounding and block unexplained differences.

| Fictional check | Expected result |
| --- | --- |
| A has two shares at ₹120 with ₹100 cost. B has five at ₹75 with ₹80 cost. | Invested ₹600, value ₹615, unrealized gain ₹15. B ranks first at 60.98%, A at 39.02%. The chart and table agree. |
| B's price is missing | Show ₹240 for one of two priced holdings. Do not present a full portfolio gain or imply A is the entire portfolio. |
| A broker reports ten owned, of which three are pledged | Exactly ten owned where the broker defines the three as a subset. Separate pledged and available quantity. |
| A second distinct account owns three more A shares at ₹110 cost | Combined A quantity five, invested ₹530 and average cost ₹106. Keep both account details. Reimporting either account changes none of these totals. |
| Provider denies access, returns a partial payload or fails after page one | Keep the previous version and its date. Explain the failure and offer retry or reconnect. |

History, intraday positions, derivatives, mutual funds, cash, dividends and
realized returns require distinct permissions and evidence. A holdings snapshot
cannot reconstruct lifetime performance or index comparisons. Company search,
benchmark data and simulations remain separate follow-ups. Confirm data rights
before using a broker feed for any of them.

## Definition of working

For every broker, record **documented**, **synthetic test passed**, **provider
test passed**, **owner verified**, and **approved for other users** separately.
An unavailable sandbox is recorded as such. A real test can still establish
owner verification when authorized. None of these labels implies the next.

- Verify a real, consented account against the broker on two dates, including
  a fresh login after expiry. Require exact supported instrument identities
  and quantities, no missing or duplicated rows, and no unexplained money
  differences at the same price and precision. Include an empty and a changed
  portfolio using a provider test account or synthetic fixtures where needed.
  No trade is required to create test data.
- Test cancellation, wrong account, concurrent tabs, reused callback, changed
  owner, network loss after acceptance, duplicate refresh, rate limiting,
  worker crash, disconnect during sync and restoring a pre-disconnect backup.
  Verify another user's portfolio cannot be seen, replaced or exported.
- Walk the actual packaged UI on desktop and mobile. Require a visible chart
  for a priced portfolio, sensible missing-data messages and a matching
  holdings table. Check no token or account data appears in logs or exports
  beyond the intended authorized export fields.
- Run relevant backend, frontend, browser, PostgreSQL, backup/restore and
  existing upload regression checks. Verify the broker-off profile still
  works offline. Keep a per-provider off switch and retain the last good
  permitted version. Record failures alongside fixes and owner feedback.
- Before any invited pilot, confirm multi-user rights, approved India-only
  processing, costs, support and recovery. Rehearse the proposed 25-user,
  five-concurrent-user pilot with synthetic data and agreed limits. Provider
  approval timelines and operating costs remain unknown.
