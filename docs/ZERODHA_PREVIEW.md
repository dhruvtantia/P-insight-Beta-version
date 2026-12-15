# Zerodha sample portfolio and private preview

## Try the offline version first

Open [the preview](http://127.0.0.1:8765) if it is running. Otherwise, in
Terminal, from the P-Insight project folder run the following commands.

```sh
./scripts/zerodha --check
./scripts/zerodha
```

Keep that terminal open. Use a private browser window and the exact numerical
address above. The normal W9 app at port 3009 remains separate. This preview
does not need Docker, Supabase, AWS, Vercel, new accounts or files.

1. Choose **Two delivery holdings**, check the fictional-data box and select
   **Start sample import**. Choose **Return with sample holdings**. The
   intermediate page simulates a redirect. It never asks for a login.
2. Check ₹600 invested, ₹615 value, ₹15 gain, and 39.02% / 60.98% weights.
   Expand both rows. Enter **2** for the row count and check each **Match**
   box. Try **3** to see the mismatch warning. Reloading resets manual checks.
3. To save, follow step 4 below. To test exceptions first, choose
   **Try another sample**. In the exception sample expect four rows,
   three issues, two excluded, one priced at ₹240 in total, and no aggregate
   gain. Try **Only issues**, an empty account, cancellation, a wrong account
   and a service outage. These cannot overwrite a saved portfolio.
4. Select **Clear preview** and close the private window. Stop a server
   started in Terminal with Control-C. If you closed the first browser without
   clearing, return in the original browser, wait for expiry or restart the
   server. Only one browser session can hold a comparison at a time.

The launcher checks the backend Python specified by `PINSIGHT_PYTHON`,
`backend/.venv/bin/python`, a local absolute interpreter path in
`.local-runtime/zerodha-python`, then Poetry. This checkout uses the local path
file. It contains no account information. For a fresh checkout use the
[pinned Python 3.12 and Node toolchains](BUILD_DELIVERY.md) and installed
frontend dependencies. No install happens on startup. Use an absolute path
to the backend environment if the launcher cannot find it.

## Step 1 · Access decision, 15 December 2026

The owner selected Zerodha. The approved test path today is synthetic on the
local computer. The separate personal path is conditional. No account holder,
app registration, private India-based environment or real broker result has
been verified. Never connect the W9 demo, an ordinary development machine,
CI or a public server to a real account.

- [Kite Connect Personal](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/how-do-i-sign-up-for-kite-connect)
  includes holdings at ₹0. It can also authorize orders. The preview uses
  a narrow set of calls. It does not make the key itself read-only.
  Live market feeds and historical candles are separate.
- [Zerodha's FAQ](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/kite-connect-api-faqs)
  says there is no Kite sandbox. [Static IP rules](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/static-ip)
  apply to placing orders. There is no need to buy an IP, VM, market feed or hosting.
- [Kite terms](https://kite.trade/terms/) limit use to India and restrict
  copying, redistribution and third-party platforms. Check licensing before
  retaining anything or inviting anyone. A private trial gives no launch rights.
- Follow [India-only data requirements](DATA_RESIDENCY.md). Before real use,
  confirm eligibility and review the browser, dedicated private runtime,
  broker processing and support locations, network, backups and telemetry.
  Keep credentials and holdings out of development tools, browser sync,
  screen capture, crash reports and chat. The prompt is an attestation and
  cannot verify geography or provider residency. If uncertain, use samples.
- Register exactly `http://127.0.0.1:8765/kite/callback` for the dedicated
  app. Use the same browser throughout. No postback, public tunnel or port
  forwarding. Authorize on the official Kite site only. Never enter a Kite
  password, PIN or OTP into P-Insight.

## Step 2 · Private round trip when approved

Do this only on the approved private path after the checks above. Do not
share the inputs or this session with a developer, agent or screen recorder.

1. The owner needs an active personal Zerodha account, ideally with a
   delivery holding for comparison. No purchase is needed. Log in or sign up
   at [Kite Connect](https://developers.kite.trade/). Create a dedicated
   **Personal** app for your own client ID, name it P-Insight Personal and
   use the exact redirect URL above. Keep any existing app settings intact.
   If the console requires an unexpected payment or rejects the redirect,
   stop and report only the category of the issue.
2. Stop the sample process first. In a private terminal in the approved
   installation, run `./scripts/zerodha --personal`. Confirm the stated
   conditions only if true. Enter the app key, app secret and expected
   client ID at the three hidden prompts. Never put them in shell arguments,
   environment files, chat or the browser. The public app key necessarily
   goes to the official Kite login URL. The secret stays on the server.
3. Open the [local preview](http://127.0.0.1:8765) in a private browser window
   on that same machine. Type the one-time local unlock code from the terminal.
   Review consent and select **Continue to Kite**. Check the domain is
   `kite.zerodha.com` over HTTPS before authenticating there. Return in the
   same browser within five minutes. Never copy the callback address.
4. Check the masked account and compare each row as below. A failed exchange
   needs a new sign-in. To retry after clearing, stop and restart the private
   process. If another account returns, the server refuses to fetch holdings.
5. Clear the preview and stop the process with Control-C to release the app
   details. Close the private window. Local clearing does not revoke the Kite
   session. Use Kite's master logout if immediate broker-side revocation is
   needed. [Kite session documentation](https://kite.trade/docs/connect/v3/user/)
   describes ordinary expiry the following day at 6 a.m. and earlier revocation.

The [server](../backend/broker_preview/server.py) binds the one-use attempt
to the unlocked browser through an HTTP-only Lax session cookie. The return
is a top-level GET. A matching attempt is consumed before any network call.
The [client](../backend/broker_preview/kite.py) exchanges the request token
at `POST https://api.kite.trade/session/token`, checks the broker, app and
expected account, then requests `GET https://api.kite.trade/portfolio/holdings`.
The expected ID is a local comparison input. Only the broker response
identifies the account. There is no password capture, order endpoint,
background refresh, access-token store, database connection or app login
through this flow. Sales, holdings and identity remain separate concerns.

The callback query can contain a short-lived credential. The launcher disables
access logging, uses a clean redirect, refuses proxies from environment settings
for API calls, and serves local assets with no-store and no-referrer headers.
These measures do not control a browser's history, system swap, extensions,
network interception, terminal recording or provider infrastructure. Raw API
results and access tokens are used transiently. The server keeps the normalized
preview in memory until cleared or 15 minutes after unlock. The app key,
secret and expected account stay in the private process until it stops.

## Step 3 · Reconcile before any saving

Open Kite Holdings side by side. Use the same account and scope. Compare after
settlement or outside trading hours where possible. The displayed IST time
is the response fetch time. The endpoint does not establish each quote's time.

- Confirm the row count independently. Check exchange, symbol, ISIN against
  available broker records, instrument type, quantity, cost, last price and
  P&L. A response with no pagination marker may still omit rows. A check mark
  only records your comparison for this page. It is not proof of completeness.
- The [mapper](../backend/broker_preview/holdings.py) uses
  [Kite's holdings fields](https://kite.trade/docs/connect/v3/portfolio/).
  It adds [settled and T1 units](https://kite.trade/forum/discussion/15315/why-quantity-t1-quantity-realised-quantity-for-this-holding)
  once, never adds delivered or pledged units and never subtracts
  [same-day sales](https://kite.trade/forum/discussion/16259/holdings-quantity-vs-used-quantity-after-an-intraday-partial-sale-of-a-settled-cnc-holding)
  a second time. Verify both ordinary and unsettled rows before relying on
  these rules. No positions, cash, separate mutual fund endpoint or trade
  history are included.
- NSE/BSE CNC records with checksum-valid INE or INF identifiers are
  candidates for comparison. These fields alone cannot prove equity or ETF
  classification. Verify the security type independently. Ambiguous units,
  duplicate listings or ISINs, unknown margin status, funded holdings and
  unsupported rows remain visible outside totals. Missing cost or price is
  never filled. Weights use priced rows only. The calculation retains decimal
  precision until display. A broker P&L difference over ₹0.01 is flagged.
- Stop on any unexplained difference. Recheck account, price time, product,
  settlement, missing cost and margin funding. For a clean check verify every
  row and the totals independently, then repeat after a fresh login on another
  trading day. No saved import or dashboard update is available in this step.

Report only sample vs personal, pass/fail, row counts, number of issues,
discrepancy categories and whether reconnect worked. No screenshots, account
IDs, symbols, money values, exact URLs, keys or tokens are needed.

## Step 4 · Save and sync fictional holdings

1. In the two-holding sample, enter **2**, check both **Match** boxes and
   select **Save portfolio**. This creates version 1. **Clear preview**
   closes the temporary comparison. **Open saved holdings** brings it back,
   even after restarting the process.
2. Select **Back to sync**. Run **Start sample sync** with the same sample.
   Check both rows and the count again, then **Confirm unchanged**.
   The sync time advances and the version stays at 1.
3. Choose **Changed holdings** on the next sync. Check the proposed update
   to A, removal of B and addition of C. Confirm only after comparing both
   rows. Expect version 2, ₹480 invested, ₹545 value and ₹65 gain.
4. Simulate an outage or incomplete import and reopen the saved holdings.
   Version 2 remains readable. To return to A and B, confirm the original
   sample again. This creates version 3.

The offline launcher uses a single shared fictional owner. Anyone with local
access to the sample app can view or change this sample. Never enter real
data. The server accepts only complete, confirmed copies of known fixtures.
Each change uses the core revision service inside one SQLite transaction.
The source, version and visible positions commit together. Old confirmations
cannot replace a newer revision. Refresh is manual. No enrichment worker runs.

The local file is `.local-runtime/mock-zerodha/portfolio.db` under the project.
It is outside Git, W9 backups and the private connector. The W9 dashboard
will not show this portfolio. Use **Open saved holdings** here instead.

## Repeatable checks

Run from the repository root with the backend environment active. The browser
check starts its own disposable servers and database. It requires installed
frontend packages and Chrome. It never changes the saved sample.

```sh
(cd backend && python -m pytest -q tests/test_zerodha*.py)
(cd backend && python -m tests.zerodha_browser)
```

The tests simulate both the exchange and holdings on the server. Browser
tests include a simulated cross-site return, callback replay, second browser
isolation, clearing across tabs, small screens and automated accessibility
checks. They do not prove broker availability, personal eligibility, consent
on Kite, real portfolio accuracy, residency or multi-user rights.

The final command starts its own short-lived server on a separate port,
replaces both the login site and the API with local fixtures and exercises the
private screen, rejected unlock, consent, cross-site return, expected account,
masking and clearing. It never requires credentials.

**Step 4 checks** · 110 Zerodha tests passed, including stale confirmations,
concurrent first saves, forced interruption during a write, reopening on a new
process boundary, and source and price integrity checks. The browser suite
passed 9 tests including its parent test plus the private-screen rehearsal.
No Kite account or hosted service was connected. W9 recovery and PostgreSQL
rehearsals are separate from this local SQLite check.
