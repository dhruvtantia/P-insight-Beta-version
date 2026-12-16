# Local personal price feed — plan

**Decision (owner, 2026-12-15):** allow an external price feed for the owner's own machine only. This reverses `provider_policy.py` for one narrow case and does not approve any customer-facing feed.

**Goal:** with one opt-in setting, uploaded holdings get real prices, so Market, Fundamentals, Risk, Changes, Peers and Optimize can fill in on a local dev run.

**Finding:** the upload pipeline already calls `_fetch_live_prices_batch` (yfinance) in `upload_v2_service.py`, `upload_confirm_service.py` and `live.py`. Every call is gated by `external_provider_allowed()`. So the main change is the gate, not new fetch code.

## Guard design

New setting `PERSONAL_LOCAL_FEED_ENABLED` (default `false`). `external_provider_allowed()` also returns true when ALL hold:
- `PERSONAL_LOCAL_FEED_ENABLED` is true
- `APP_ENV == 'development'`
- `DATABASE_URL` is SQLite (a local file)
- `LIVE_API_ENABLED` is true

`Settings` validation rejects the flag in `staging`, `production`, with PostgreSQL, or together with `AUTH_ENABLED` false. The existing rule that `EXTERNAL_PROVIDER_INTEGRATION_ENABLED` is test-only stays.

Both the guard and the validator are tested for every refused combination.

## Labelling (so nobody mistakes it for a licensed feed)

- Prices fetched this way keep the existing `price_status` values but carry source `yfinance (personal use, unverified)`.
- A banner on Dashboard, Holdings and Market: "Personal-use prices from Yahoo Finance via yfinance. Not for redistribution."
- `docs/PROVIDER_RIGHTS_AND_RETENTION.md` gets a new row: personal local use only; no customer display; no storage in shared or production databases.

## Tasks

1. **Guard and settings (TDD).** Tests: allowed only in the one combination; refused for staging, production, PostgreSQL, flag off, `LIVE_API_ENABLED` off; `test_external_feeds_cannot_be_enabled_for_customer_environments` still passes. Files: `core/config.py`, `core/provider_policy.py`, `tests/test_provider_policy_personal.py`.
2. **Dev profile.** `scripts/dev_personal.sh` takes `--prices` which sets the flag. Default stays off. Doc: `docs/PERSONAL_DEV.md`.
3. **Source label and banner.** Backend source string; one frontend banner component shared by Dashboard, Holdings, Market. Test: banner shows only when the source is the personal feed.
4. **Run it for real, with synthetic tickers only.** Upload the synthetic CSV with `--prices`; confirm prices land, market-basis allocation appears, Risk shows beta and standard deviation. Record which pages stay empty (Optimize 500 is a separate backend defect; investigate separately). Update `docs/PAGE_STATUS.md`.

## Not in this plan

- Any real portfolio or broker connection (separate owner approval; Kite terms).
- Any deployed or customer-facing feed. For launch, a licensed Indian provider is still needed.
- Fixing the `/optimization/full` 500.

## Risks to confirm

- yfinance is unofficial and breaks without notice; Yahoo's terms restrict it to personal use. Fine here, not for launch.
- With a real portfolio, tickers (not quantities) leave your machine to Yahoo. Today's plan uses synthetic tickers only.

## Ledger (execution, 2026-12-15)

- Task 1 done: guard and validator, 10 tests RED then GREEN (`backend/tests/test_provider_policy_personal.py`).
- Task 2 done: `scripts/dev_personal.sh start --prices`.
- Task 3 done: `PERSONAL_FEED_NOTICE` banner on Dashboard and Holdings (3 frontend tests RED then GREEN). Market has no holdings list, so no banner yet.
- Task 4 **blocked: plan defect.** The plan said uploads already call the yfinance fetch. That is only the legacy path (`upload_v2_service`). The current import runs through the durable job worker, which uses a closed adapter set (`app/market_data/adapters`, mode `offline` or `synthetic`) and validates results in `job_effects.validate_result`. With the flag on, a real upload still gives "offline" and "Price missing" (checked in the browser, 10 holdings). Prices need a new adapter mode, which touches the Observation `Source` type, job validation, the read model, budgets and the generated API types.
