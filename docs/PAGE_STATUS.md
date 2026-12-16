# Page status after restoring navigation (2026-12-15)

How this was produced: `scripts/dev_personal.sh start`, signed in as synthetic user 1, imported the
synthetic 10-stock CSV (all 10 rows accepted, worker finished with "provider disabled"), then opened
every page and read the visible text and console errors. Nothing here uses real data. No live price
feed is available (blocked outside test mode), so "unavailable" below is mostly the missing-prices limit.

Legend: **Works** = shows real saved data. **Honest empty** = says clearly what is missing. **Misleading** = shows a wrong or confusing message. **Broken** = fails.

| Page | Status | What the user sees | Likely cause | Fixed by |
|---|---|---|---|---|
| `/dashboard` | Works | Cost-labelled sector chart, top holdings, risk snapshot (HHI, diversification), holdings table | Restored in this branch | done |
| `/holdings` | Works, weights empty | Table with cost; price, value, P&L and weight columns show "—" | No prices; page has no cost fallback | Next plan: reuse `buildDashboardView` |
| `/sectors` (Allocation) | Honest empty | "No sector data available" | Same: only market weights; no cost fallback | Next plan: reuse `buildDashboardView` |
| `/market` | Honest empty | Indices, movers, sectors "unavailable"; headlines request failed | No approved feed (`provider_not_approved`); feed calls return 503 | Prices plan |
| `/fundamentals` | Honest empty | "Fundamentals available for 0 of 10 holdings" | No provider | Prices plan |
| `/risk` | Honest empty | "Analytics unavailable: fewer than 2 holdings have usable price history"; Risk Insights says "No portfolio data loaded" | No price history. Risk page reads the legacy portfolio context, so even the concentration part is empty | Prices plan; then point Risk Insights at the read model |
| `/changes` | Honest empty | "History build failed", position cost shown | No price history | Prices plan |
| `/simulate` | Honest empty | "Simulation unavailable: holdings do not have usable market values" | Simulator needs market values; cost weights would work for the weight simulation | Next plan: cost-weight fallback |
| `/optimize` | Misleading | "Optimization failed: Service unavailable. Make sure the backend is running" | Backend `/optimization/full` returns a server error (same defect seen in the July baseline), browser reports it as a CORS block | Prices plan (fix endpoint; correct the message) |
| `/peers` | Loads | Holding picker; comparison needs fundamentals | No provider | Prices plan |
| `/news` | Honest empty | "News provider not configured" (asks for `NEWS_API_KEY`) | No key by design | Later |
| `/watchlist` | Works | Add form and empty list | n/a | none |
| `/portfolios` | Works | Saved portfolio, rename, refresh, delete, import progress | n/a | none |
| `/upload` | Works | CSV and single-sheet .xlsx imported; 10 of 10 rows | Format limits unchanged (no .xls, single sheet) | Prices/analytics plan (.xls, multi-sheet) |
| `/advisor` | Misleading | "Risk profile: aggressive, HHI 0.000, 0 sectors" | Advisor computes concentration from market weights; with none it reports zeros as if real | Next plan: show "unavailable" or use the cost basis |
| `/account` | Works | Export and delete controls; says fulfilment is unavailable here | Local environment | none |
| `/brokers` (not in nav) | Blocked on purpose | "This page is not available in this version." | Hidden by design | Broker plan |

## Console errors seen

- `/market`: 503 on feed requests (expected, provider not approved).
- `/optimize`: CORS-looking failure for `/api/v1/optimization/full`; this is a masked 500 from the backend, not a real CORS setting.
- No errors on dashboard, holdings, portfolios, watchlist, account.

## What this tells us

1. Almost everything that looks "broken" is the price-feed block, not lost code. One approved price source brings back Market, Fundamentals, Risk, Changes, Optimize and Peers together.
2. Three pages can be made useful **without** prices by reusing the cost fallback: Holdings (weights), Allocation, Simulate (weight simulation).
3. Two pages show wrong information and should be fixed before anyone else sees them: Advisor (zero HHI shown as a result) and Optimize (misleading error).
