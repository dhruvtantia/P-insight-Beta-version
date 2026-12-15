# P-Insight codebase audit and broker plan

**Date:** 15 December 2026 · **Author:** Claude Code, at the owner's request
**Audited:** `main` (`c2a31df`), the handoff branch `codex/claude-handoff-2026-12-15` (`984b571`), the pre-Codex baseline `95222f6` (22 July 2026), every tracked document and the GitHub branch list.
**Not done yet:** the app was not run during this audit. Every finding below comes from reading code, configuration and git history. Running both versions side by side is the first step of the plan.

---

## 1. Summary

1. **Nothing you built was deleted. It was switched off.** The Risk, Fundamentals, Simulate, Optimise, Peers, Market, News, Watchlist and Advisor pages are byte-for-byte identical to July. Two switches hide them:
   - the local app settings in [`compose.w9.yml`](../compose.w9.yml) (lines 26–41) turn off live market data and every analytics feature;
   - [`coreRoutes.ts`](../frontend/src/lib/coreRoutes.ts) and [`CoreFeatureGate.tsx`](../frontend/src/components/layout/CoreFeatureGate.tsx) let only 5 pages through. Every other page shows "This page is deferred from the working core".
2. **Four pages were rewritten and lost content:**
   - the dashboard (427 → 43 lines), which lost the risk snapshot card (HHI, diversification score), the action centre and the advisor panel;
   - Holdings and Portfolios;
   - Upload, whose page moved into a new component.
3. **Your analytics engine is intact.** Beta, annualised volatility (standard deviation), annualised return, Sharpe, Sortino, max drawdown, VaR 95%, tracking error, information ratio, alpha, the correlation matrix, HHI, effective N, the diversification score, the top-3 weight and the optimiser/efficient frontier all exist. So does the ⓘ hover help (`TooltipHelp`, with 37 written explanations).
4. **What has never existed:** XIRR (confirmed: the word appears nowhere in the July or current code), *actual* money-weighted portfolio CAGR, and any working broker connection beyond a synthetic Zerodha preview.
5. **What Codex did, Oct 19 – Dec 15 (~165 commits):**
   - user accounts with per-user data separation;
   - a safe, revisioned import pipeline;
   - durable background jobs on PostgreSQL;
   - security and dependency controls;
   - 1,857 backend tests and 19 browser tests;
   - a 290-line broker plan plus a tested synthetic Zerodha flow;
   - 63 new process documents.

   The foundation is genuinely useful for a multi-user product. The cost was two months with almost nothing new visible, and a local app that now needs Docker and PostgreSQL to run.

---

## 2. Repository map

| Area | What it is | Size |
|---|---|---|
| `backend/app/api/v1/endpoints/` | 20 FastAPI routers: portfolio, analytics, quant, optimization, frontier, history, snapshots, market, news, peers, watchlist, advisor, ai_chat, live, brokers, upload, portfolios_mgmt, account, observations, system | |
| `backend/app/services/` | 31 services, ~7,900 lines. The core is `portfolio_service`, `portfolio_read_model`, `upload_v2_service`, `history_service`, `snapshot_service`, `revision_service`, `durable_jobs`, `ai_advisor_service` and `broker_service` (the old broker scaffold) | |
| `backend/app/analytics/` | `risk.py`, `returns.py`, `benchmark.py` (NIFTY 50), `correlation.py`, `quant_service.py`, `commentary.py` | ~1,400 lines |
| `backend/app/optimization/` | Covariance, expected returns, objectives, efficient frontier, optimiser service (SciPy) | ~1,400 lines |
| `backend/app/data_providers/` | `uploaded` (database holdings), `live` (yfinance prices), `broker` (scaffold), `file`. The `mock` provider is disabled | |
| `backend/app/connectors/` | `zerodha.py` and `ibkr.py`, placeholders that return "not configured" | |
| `backend/app/market_data/` | W6 provider adapters, budgets, storage | |
| `backend/broker_preview/` | **The new Zerodha preview** (handoff branch only): its own small server on port 8765, the Kite login URL and token exchange, a holdings fetch, a SQLite store and synthetic samples. Not connected to the main app | ~1,060 lines |
| `backend/tests/` | 72 test files | |
| `frontend/src/app/` | 25 Next.js pages, listed in §4 | |
| `frontend/src/components/` | Charts, risk, fundamentals, modules (summary cards, holdings table), advisor, action centre, layout | |
| `frontend/broker-preview/` | Standalone UI for the Zerodha preview | |
| `scripts/` | `local_release.py` (start/stop/backup for the local app), the `zerodha` launcher, 12 `check_w*.py` verification scripts, security/licence tooling | |
| `deploy/` | India and staging *proposals* only. Nothing is provisioned | |
| `compose.w1.yml`, `compose.w9.yml`, `docker-compose.dev.yml` | Docker profiles. W9 is the current "local app" | |
| `.codex_phase11_poetry/` | ⚠️ **A Python virtual environment committed to git** (1,967 files, May 26). It should be removed from tracking | |

**Stack:** Next.js (App Router) + TypeScript + Tailwind + Zustand · FastAPI + SQLAlchemy + Alembic · SQLite (development) or PostgreSQL (W9) · yfinance for prices and history, FMP as a fallback · Supabase JWT auth (optional), or local "synthetic identities" in W9.

**How data flows:** a portfolio enters by upload (or, eventually, broker) → it's saved as a *revision* → the read model builds holdings with prices, weights and sectors → the analytics endpoints compute metrics on demand. Quant metrics need about a year of daily price history per holding plus NIFTY 50, fetched live through yfinance. **That is why the analytics show nothing while `LIVE_API_ENABLED=false`.**

---

## 3. Documents and what each says

**Product (read these first)**
- `docs/product-functional-specification.md` (May 2026, 1,603 lines): **the original product vision.** It specifies 22 features, data objects, failure behaviour, recommendation logic and the first-run experience. This is the source of truth for "what P-Insight should be".
- `README.md`: the feature list (upload, dashboard, risk/quant, fundamentals, peers, market, watchlist, snapshots, AI advisor) plus Codex's status notes.
- `docs/CLAUDE_HANDOFF.md`: Codex's handoff. It lists your reported problems: uploads fail, and simulation, company search, pie charts, top holdings and weights are missing.

**Broker work (Codex, 15 Dec)**
- `docs/BROKER_IMPORT_PLAN.md`: a detailed, sensible plan. Zerodha goes first, with smallcase Gateway as the multi-broker candidate. It covers an 8-step proof process, reconciliation rules, worked arithmetic examples and draft questions for vendors. **Reused in §7.**
- `docs/ZERODHA_PREVIEW.md`: how to run the synthetic preview, plus a gated "personal" path for a real Kite account.

**Audits from before Codex (useful baselines)**
- `AUDIT_REPORT.md` (17 Jul, by Claude), `docs/codebase-audit-2026-05-24/`, `-05-27/` (scored deployment readiness at 44/100: no auth, live-data failures) and `docs/codebase-audit-2026-06-27.md`.
- `docs/ARCHITECTURE_AUDIT.md` (Apr) and `docs/backend-module-contracts.md` (Apr–May): module boundaries.
- `MASTER_ACTION_PLAN.md`, `P-Insight_Production_Roadmap.md` and `docs/hardening-tracker.md` (Jul): marked superseded.

**Codex process docs (Oct–Dec)**, mostly evidence records:
- Plans and status: `EXECUTION_PLAN`, `EXECUTION_STATUS`, `WORKABLE_APP_EXECUTION_PLAN` (618 lines), `CORE_RELEASE`, `PRODUCTION_READINESS`, `LAUNCH_READINESS_2026_12_12`, `LOCAL_FIRST_PERSONAL_ACCEPTANCE`.
- Stage contracts: `W0_W1_VERIFICATION`, `W1_LOCAL_RUNTIME`, `W3_REVISION_CONTRACT`, `W4_IMPORT_CONTRACT`, `W5_DURABLE_JOBS`, `W6_PROVIDER_QUALITY`, `W7_PORTFOLIO_READ_MODEL`, `W8_CORE_BROWSER`, `W9_LOCAL_RELEASE`; `docs/features/M0–M13`; `docs/audits/*`; `docs/evidence/*`.
- Security and build: `AUTH_IDENTITY`, `RUNTIME_SAFETY`, `SECRET_SCANNING`, `DEPENDENCY_POLICY`, `BUILD_DELIVERY`, `LICENSE_REVIEW`, `FRONTEND_LINT`, `TRACKED_RUNTIME_REVIEW`, `COMPUTATION_CACHE_CONTRACT`, `DATA_PROVENANCE_CONTRACT`, `UPLOAD_COMPATIBILITY`, `PROVIDER_RIGHTS_AND_RETENTION`.
- India and hosting: `DATA_RESIDENCY` (your decision: portfolio data stays in India), `INDIA_DEPLOYMENT_PROPOSAL`, `INDIA_DATA_FLOW_REVIEW`, `STAGING_ACCEPTANCE_CHECKLIST`. Nothing is provisioned.
- How to run: `LOCAL_APP.md` (Docker), `LOCAL_DEVELOPMENT.md`.

**Recorded decisions still in force:** India-only data residency; release a working core first and attach the other features later; minimal spending before income; no real portfolio data in the synthetic W9 app.

---

## 4. Feature status

✅ = works in code · 🔒 = code intact but hidden/disabled · ✂️ = rewritten or reduced by Codex · ❌ = missing or a placeholder

| Feature (spec #) | Before Codex (Jul) | On `main` now | What it takes to restore |
|---|---|---|---|
| Upload CSV/XLSX (4) | ✅ 1,050-line page | ✂️ new component; your real files fail | Reproduce with an anonymised file. Now secondary (see §7) |
| Dashboard (6) | ✅ KPIs, sector donut, top holdings, risk snapshot, action centre, advisor | ✂️ KPIs, sector chart, top holdings, table only | Restore `RiskSnapshotCard` and `ActionCenter` on top of the new data layer |
| Holdings table (7) | ✅ | ✂️ reduced (159 → 112 lines) | Check columns against the spec: weight, P&L %, sector, links |
| Sector allocation (8) | ✅ | ✅ (route "Allocation") | Verify |
| Fundamentals (9) | ✅ | 🔒 page unchanged | Re-enable flag + route; needs a live data provider |
| Peers (10) | ✅ | 🔒 unchanged | Same |
| Risk & quant (11) | ✅ | 🔒 unchanged | Same; needs price history |
| Optimise/frontier (12) | ✅ | 🔒 unchanged | Same |
| **Simulate weights (13)** | ✅ 551 lines | 🔒 unchanged | Re-enable route; check it reads the new portfolio model |
| Changes/snapshots (14) | ✅ | ✂️ (800 → 662) + 🔒 | Re-enable, verify |
| Market overview (15) | ✅ | 🔒 | Re-enable; yfinance reliability was already a problem in May |
| News (16) | ✅ (optional API) | 🔒 | Optional |
| Watchlist (17) | ✅ | 🔒 | Re-enable |
| AI advisor (18) | 🟡 rule-based + LLM scaffold | 🔒 | Later |
| Action centre (19) | ✅ | ✂️ removed from dashboard | Restore |
| **Broker sync (20)** | ❌ scaffold | ❌ main; 🟡 synthetic Zerodha preview on handoff branch | §7 |
| Screener (21) | ❌ placeholder | ❌ | Later |
| Login / multi-user | 🟡 Supabase scaffold | ✅ local identities + JWT verification; per-user data | Choose a real identity provider before others use it |
| Sidebar & look | ✅ grouped nav with icons, 13 links | ✂️ 5 plain links | Restore the July sidebar, gated by the feature registry |

---

## 5. Analytics metrics: what exists versus what you asked for

| Metric you asked for | Status | Where |
|---|---|---|
| Portfolio beta (vs NIFTY 50) | ✅ | `analytics/risk.py`, `schemas/quant.py` |
| Std dev of returns, past year | ✅ as annualised volatility, plus downside deviation | `risk.py` |
| Yearly return | 🟡 "annualised return", **but it's hypothetical**: today's holdings at today's weights over the past year | `returns.py` |
| CAGR | 🟡 the same number is labelled "CAGR over the period". Not your actual money-weighted return | |
| **XIRR** | ❌ never built. **Needs dated buys and sells**, which a holdings snapshot doesn't contain | see §7 |
| HHI | ✅ with a tooltip | `frontend/src/lib/risk.ts`, `constants` |
| Diversification score / effective N | ✅ with tooltips | same |
| Concentration ratio | ✅ largest holding, top-3 **and top-5 combined weight** (56.4% on the test portfolio), largest sector, with plain-English commentary (corrected after the live run) | `risk.ts`, `ConcentrationBreakdown.tsx` |
| Top 5 holdings | 🟡 top-5 *weight* and a top-holdings bar chart exist; no dedicated top-5 *table* | `TopHoldingsChart.tsx` |
| Sharpe, Sortino, max drawdown, VaR 95%, tracking error, information ratio, alpha, correlation | ✅ | `risk.py`, `correlation.py` |
| Simulate different weights | ✅ code, 🔒 hidden | `app/simulate/page.tsx` |
| **ⓘ hover help** (full name + one-line meaning) | ✅ `TooltipHelp` + `METRIC_TOOLTIPS` (37 entries), used in 15 components | `components/common/TooltipHelp.tsx`, `constants/index.ts` |

**Gaps to close:**
- Tooltips are missing for Sortino, alpha, tracking error, information ratio, downside deviation and correlation.
- No tooltips exist yet for XIRR, CAGR or the top-5 ratio.
- Your example, "HHI — Herfindahl-Hirschman Index: …", is exactly the existing pattern. New metrics just need a `METRIC_TOOLTIPS` entry.

---

## 6. How far away we are

**Local version that works properly (just you, your own computer):** close. The code exists. The work is:
1. Run `main` and the July version side by side, then list what really breaks.
2. Turn the feature flags and live prices back on for a *personal* local profile (not the synthetic W9 one), and restore the July sidebar and dashboard cards.
3. Fix each page that broke against Codex's new portfolio/revision data layer. The most likely breakage is where the July pages read data in the old shapes.
4. Get one real portfolio in: Zerodha personal connection, or an upload fix.
5. Add XIRR (needs transactions) and the missing tooltips.

Rough size: **one to two weeks of focused work**, mostly steps 1–3. That's an estimate until step 1 is done.

**From there to an app other people can use:** much further, mainly for non-code reasons.
- **Broker access for other users** needs commercial approval: Kite multi-user is approved case by case; smallcase Gateway requires onboarding and a commercial agreement. The timeline is set by the vendors, not by us.
- **Hosting in India** with a real identity provider, backups, monitoring, a privacy policy and terms, plus DPDP Act obligations for personal financial data.
- **Market data licensing:** yfinance is not licensed for a commercial product. A paid India market-data source is needed before launch.
- **Regulation:** stay a *tracking and analytics* tool. Buy/sell recommendations to the public can count as investment advice under SEBI's Investment Advisers rules. The optimiser and "action centre" wording needs care.

A small private pilot (5–25 people) is realistically **months**, not weeks, because of the broker approvals. Code isn't the bottleneck.

---

## 7. Broker connection pipeline: research and plan

**Decision recorded (owner, 15 Dec 2026):** broker connection becomes the primary way to get a portfolio into the app. File upload stays, but as a secondary path.

### Options in India (checked 15 Dec 2026; confirm with each provider before committing)

| Route | How the user logs in | Holdings | Cost / access | Fit |
|---|---|---|---|---|
| **Zerodha Kite Connect** | Redirect to kite.zerodha.com → request token → server exchanges it for an access token. The token expires at 6 a.m. the next day | ✅ `GET /portfolio/holdings` | Personal plan **free** (holdings, no market data). Connect plan ₹500/month per app. **An app works for one Zerodha ID by default; multi-user requires emailing Zerodha.** Kite terms limit use to India | Best first proof for *you*. Multi-user is uncertain |
| **smallcase Gateway** | Their SDK opens the user's broker login. Your server creates a transaction and reads the holdings | ✅ snapshot of stocks/ETFs (MF for some) | Needs commercial onboarding, keys, an approved domain. Price on request | **Best multi-broker route.** About 20 brokers, including Zerodha, Groww, Upstox, Angel, Dhan, ICICI, HDFC, Kotak, 5paisa, Motilal. Zerodha can refresh without re-login; other brokers need the user to log in again |
| Upstox | OAuth 2 redirect; token until 3:30 a.m. | ✅ | Free API; Codex found new *business* onboarding paused | Direct option if Gateway is unavailable |
| Fyers, ICICI Breeze, Dhan | OAuth-style or token | ✅ | Mostly free | Direct options per broker |
| Angel One SmartAPI | API key + client code + PIN + TOTP | ✅ | Free | ❌ Users would have to hand you their PIN and TOTP. Not acceptable |
| **Account Aggregator (CDSL/NSDL as data providers)** | Consent through an AA app (e.g. via Setu/Finvu/Onemoney) | ✅ demat holdings across *all* brokers, plus mutual funds | You must become a registered data user under a regulator, or work through a licensed partner | Best long-term, broker-independent route. Slower to set up |
| **CAS PDF (CDSL/NSDL monthly statement)** | User uploads the emailed PDF | ✅ all demat holdings + MFs | Free (`casparser` library) | Universal fallback; reuses the upload path |

### Proposed build order

1. **Phase A: you only, local, Zerodha (start now).**
   - Run the existing preview (`./scripts/zerodha`), then connect *your own* account using the Kite Personal plan.
   - Then fold `broker_preview` into the main app as a real `broker` data provider: connection record → token kept server-side in memory → holdings mapped to `Holding` → saved as a new revision → dashboard and analytics.
   - ⚠️ **Location check:** Kite's terms restrict use to India, and you're in Canada. Ask Zerodha first, or run the proof from India.
2. **Phase B: tidy the model for broker data.**
   - Allow unknown average cost (currently required).
   - Use ISIN as the identity.
   - Keep per-account rows separate.
   - Add refresh, reconnect and disconnect.
   - Codex's §"Data and calculation checks" already defines the test cases.
3. **Phase C: multi-user access (runs in parallel, starts with emails).**
   - Send the vendor questionnaire already drafted in `BROKER_IMPORT_PLAN.md` to **smallcase Gateway** and to **Zerodha** (multi-user request).
   - Whichever approves first becomes the provider for the pilot.
4. **Phase D: XIRR and real returns.**
   - A holdings snapshot has no transaction history, and Kite's API doesn't give past trades.
   - Get transactions from Zerodha Console's **tradebook CSV export**, or from CAS statements.
   - This is where the upload path earns its keep: "connect broker for holdings + upload tradebook for XIRR".
5. **Phase E: Account Aggregator** as the long-term broker-independent route, once the product has traction.

---

## 8. Housekeeping found

- **`.codex_phase11_poetry/`** (1,967 files) is committed to git. Remove it from tracking and add it to `.gitignore`.
- **GitHub has 41 branches.** Most are merged Codex stages (`codex/b0x-*`, `codex/w*`), plus stale `pr-*-merge` refs. Prune the merged ones once confirmed.
- **Local git only fetches 8 branches** (`remote.origin.fetch` is narrowed), which hides the others. Reset it to the default.
- **W9 (draft PR #63) and the handoff branch are not merged into `main`.**
- **No `CLAUDE.md`.** Add one so every Claude session knows the stack, the rules and how to run things.
- **Two parallel "plans" exist** (Codex's W/B/C/M numbering, and the spec's feature numbers). Use the spec's feature list as the single roadmap from now on.

---

## 9. Open questions for the owner

1. Are you able to use your Zerodha account from Canada for the proof, or should the first live test wait until you're in India?
2. Do you want to email smallcase Gateway and Zerodha now (Phase C), given that it's the slowest step?
3. Which other brokers do your first users use (Groww, Upstox, Angel)?
4. Is there any work from January to March 2026 outside this repository? The git history starts on 31 March.

---

## 10. Side-by-side run results (15 Dec 2026, evening)

Both versions were run in dev mode (SQLite) with the same made-up 10-stock NSE portfolio, uploaded through each app's own upload page. July baseline = `95222f6` on ports 8001/3001; current `main` code (handoff branch) on 8000/3000.

**July baseline: the full analytics engine works on live data.** After a UI import ("Enrichment complete"), the Risk page showed real numbers: annualised return 1.42%, volatility 15.36%, Sharpe -0.26, Sortino -0.25, beta 0.98, max drawdown -16.3%, information ratio 0.40, Jensen's alpha 1.75%, tracking error 4.65%, portfolio-vs-NIFTY 50 table and chart, drawdown chart, and a 10x10 correlation matrix. It also showed HHI 0.113, effective N, diversification 99/100, and largest / top-3 / top-5 weights. The simulator (weight sliders, normalise to 100%, current-vs-simulated, rebalance suggestions), the dashboard (sector pie, top holdings, holdings table, risk snapshot, action centre, advisor) and the live NIFTY/SENSEX/BANK NIFTY strip all rendered. Yahoo Finance data was reachable.

**July defects found (real, pre-existing):**
- `GET /api/v1/optimization/full` returns HTTP 500 (a response-validation error), so "Apply Max Sharpe / Min Variance" and the frontier are unavailable. The browser shows it as a misleading CORS error.
- Data-quality bugs: "Dividend yield 173.7%" (a unit error), "Reliance ROE 0.0%" producing a bogus "weak ROE" suggestion, and fundamentals available for 0/10 holdings.
- Importing through the old shortcut endpoint (`POST /portfolio/upload`) skips enrichment, leaving prices and price history blank. Only the UI flow enriches.

**Current build: why your features look missing.**
1. **Login wall.** With default dev settings the frontend shows "Sign-in is unavailable" even though the backend has auth off. The app is only usable in the "synthetic identity" test mode (a fixed pair of fake users), which is why it feels unfinished.
2. **No prices by design.** `provider_policy.py` allows external market data only when `APP_ENV=test` and an explicit flag is set ("no external customer-facing feed is approved"). A normal run can never fetch live prices.
3. **Charts depend on prices.** With no prices the dashboard shows "No sector data available" and "No holdings data available" (pie chart, top holdings and weights all empty) even though the file contained sectors and quantities. July fell back to cost, so the charts always showed. **This matches your report of missing pie charts, top holdings and weights.**
4. **Background worker needed.** Enrichment (prices, sectors, history) is queued for a separate worker process; without it every stage stays "queued".
5. **Upload narrowed:** July accepted CSV, .xlsx **and .xls** up to 10 MB. Current accepts CSV and single-sheet .xlsx only. Many broker exports are .xls or multi-sheet.
6. The current import itself worked for a clean CSV (column auto-detect, 10 of 10 rows, saved as portfolio 1 / revision 1). Tickers lose the `.NS` suffix.

**Conclusion.** The analytics are not broken; they were cut off from their data and from the UI. The plan is to restore them on top of Codex's account and import foundation, which is what the next steps do.
