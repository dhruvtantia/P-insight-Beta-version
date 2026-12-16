# Page status after restoring navigation (2026-12-15)

How this was produced: `scripts/dev_personal.sh start`, signed in as synthetic user 1, imported the
synthetic 10-stock CSV (all 10 rows accepted, worker finished with "provider disabled"), then opened
every page and read the visible text and console errors. Nothing here uses real data. No live price
feed is available (blocked outside test mode), so "unavailable" below is mostly the missing-prices limit.

Legend: **Works** = shows real saved data. **Honest empty** = says clearly what is missing. **Misleading** = shows a wrong or confusing message. **Broken** = fails.

| Page | Status | What the user sees | Likely cause | Fixed by |
|---|---|---|---|---|
| `/dashboard` | Works | Cost-labelled sector chart, top holdings, risk snapshot (HHI, diversification), holdings table | Restored in this branch | done |
| `/holdings` | Works | Table with cost and "Weight % (by cost)"; price, value, P&L show "—" | No prices; weights fall back to cost | done (cost fallback) |
| `/sectors` (Allocation) | Works by cost | 6 sectors, "Cost (₹)" and "Weight % (by cost)", labelled | No prices; cost fallback | done (cost fallback) |
| `/market` | Honest empty | Indices, movers, sectors "unavailable"; headlines request failed | No approved feed (`provider_not_approved`); feed calls return 503 | Prices plan |
| `/fundamentals` | Honest empty | "Fundamentals available for 0 of 10 holdings" | No provider | Prices plan |
| `/risk` | Honest empty | "Analytics unavailable: fewer than 2 holdings have usable price history"; Risk Insights says "No portfolio data loaded" | No price history. Risk page reads the legacy portfolio context, so even the concentration part is empty | Prices plan; then point Risk Insights at the read model |
| `/changes` | Honest empty | "History build failed", position cost shown | No price history | Prices plan |
| `/simulate` | Works by cost | Sliders at cost weights, HHI 0.104; warns "10 holdings use fallback market values"; optimizer presets disabled | Cost-weight fallback; presets need price history | done (cost fallback); presets: Prices plan |
| `/optimize` | Honest error | "Optimization failed: Service unavailable" plus a note that it needs price history | Backend `/optimization/full` returns a server error (same defect seen in the July baseline), browser reports it as a CORS block | Prices plan (fix endpoint; correct the message) |
| `/peers` | Loads | Holding picker; comparison needs fundamentals | No provider | Prices plan |
| `/news` | Honest empty | "News provider not configured" (asks for `NEWS_API_KEY`) | No key by design | Later |
| `/watchlist` | Works | Add form and empty list | n/a | none |
| `/portfolios` | Works | Saved portfolio, rename, refresh, delete, import progress | n/a | none |
| `/upload` | Works | CSV and single-sheet .xlsx imported; 10 of 10 rows | Format limits unchanged (no .xls, single sheet) | Prices/analytics plan (.xls, multi-sheet) |
| `/advisor` | Honest | Risk profile shows "—, Needs market prices" (sidebar still says "0 sectors") | Advisor computes from market weights | Prices plan |
| `/account` | Works | Export and delete controls; says fulfilment is unavailable here | Local environment | none |
| `/brokers` (not in nav) | Blocked on purpose | "This page is not available in this version." | Hidden by design | Broker plan |

## Console errors seen

- `/market`: 503 on feed requests (expected, provider not approved).
- `/optimize`: CORS-looking failure for `/api/v1/optimization/full`; this is a masked 500 from the backend, not a real CORS setting.
- No errors on dashboard, holdings, portfolios, watchlist, account.

## What this tells us

1. Almost everything that looks "broken" is the price-feed block, not lost code. One approved price source brings back Market, Fundamentals, Risk, Changes, Optimize and Peers together.
2. Three pages can be made useful **without** prices by reusing the cost fallback: Holdings (weights), Allocation, Simulate (weight simulation).
3. Done: Holdings, Allocation and Simulate use the cost fallback; Advisor no longer shows zero HHI as a result; Optimize no longer blames the backend.

## With a "Current Price" column in the upload (checked 2026-12-15, synthetic 10-stock CSV)

No feed needed. The importer trusts a `current_price` column and labels each price "uploaded current price" with the recorded time.

| Page | Result |
| --- | --- |
| `/dashboard` | Market basis: Current Value ₹9,56,850, P&L +10.18%, 100% price coverage, sector and top-holdings by market value, Risk Snapshot (HHI 0.103). No "by cost" note. |
| `/sectors` | Value and weight by market value. |
| `/simulate` | Sliders at market weights. Optimizer presets still disabled (need history). |
| `/advisor` | Risk profile "conservative", HHI 0.103, 6 sectors. |
| `/risk` | Still empty: beta, volatility, Sharpe and drawdown need price history. "Risk Insights: No portfolio data loaded" is the known legacy-context defect. |
| Market, Fundamentals, Changes, Peers, Optimize | Unchanged: need a feed or history. |

Beta and 1-year standard deviation need daily price history. A price column cannot supply them; that still needs the personal adapter or a licensed provider.

## With the personal adapter (`scripts/dev_personal.sh start --prices`, checked 2026-12-15)

Synthetic 10-stock CSV with no price column; prices and one year of daily closes came from Yahoo Finance through the job worker (`JOB_PROVIDER_MODE=personal`).

| Page | Result |
| --- | --- |
| `/risk` | Works: beta 0.98, volatility (1-year standard deviation) 15.34%, Sharpe, Sortino, max drawdown -17.7%, Jensen's alpha, tracking error, cumulative chart against NIFTY 50, correlation matrix. |
| Enrichment job | Prices and History succeed. Enrichment stays "partial, provider disabled": profile, fundamentals and peers are not fetched. |
| `/fundamentals`, `/peers` | Still empty (adapter does not fetch them). |
| `/changes`, `/market`, `/optimize` | Not re-checked in this run. |

The numbers use real recent closes with invented quantities, so they describe the synthetic portfolio, not anyone's holdings.
