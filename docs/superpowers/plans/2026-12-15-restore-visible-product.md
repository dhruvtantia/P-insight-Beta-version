# Restore the Visible Product: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On top of Codex's account/import foundation, bring back the July dashboard (sector chart, top holdings, weights, HHI/diversification card) and the grouped navigation, so every restored page is reachable and shows real data or an honest "unavailable" state.

**Architecture:** All changes are frontend-only plus one housekeeping commit. When the backend reports no usable prices (`summary.allocation_available` false) the dashboard falls back to allocation **by cost**, clearly labelled, computed in a pure library function from fields every holding already carries (`cost_basis`, `sector`). Navigation moves from a hard-coded 5-route list to a catalogue whose entries are shown or blocked by the existing backend feature registry. No API, schema or OpenAPI change.

**Tech Stack:** Next.js 15 (App Router) + TypeScript + Tailwind; tests with `node --test` using the existing TypeScript-transpiling `load()` helper from `frontend/scripts/test-upload-asset-class.mjs`; FastAPI backend untouched.

**Spec:** `docs/product-functional-specification.md` §6 Dashboard, §7 Holdings, §8 Sector Allocation, §1 App Shell and Navigation; findings in `docs/CLAUDE_AUDIT_2026-12-15.md` §4 and §10.

## Global Constraints

- INR only; no real portfolios, tokens or `.env` files in git or chat.
- Do not change backend routes, response schemas or `backend/openapi.json`.
- A cost-based figure is never presented as a current value: every cost-based chart/table carries the label **"By cost: prices not available yet"**.
- Weights are never mixed: either all market-based or all cost-based within one chart.
- Frontend must still pass `pnpm run lint` (max 5 warnings) and `pnpm run type-check`.
- Node 24.19.0 is pinned; the machine runs Node 26, so run tests with the installed Node and report that.
- Work on branch `claude/restore-visible-product`, cut from `claude/audit-and-broker-plan`. One commit per task. No push, no merge.
- Hidden on purpose, no nav entry: `broker_sync`, `screener`, `ai_chat`, `legacy_frontier`, and the `/debug` page.

## Review Focus

1. **Zero holdings:** dashboard shows the existing empty state, no `NaN`, no empty charts. (Task 2, Task 4)
2. **All holdings lack a usable cost (non-INR or null):** no divide-by-zero; chart shows "unavailable". (Task 2)
3. **Sector `null`, `""` or whitespace:** grouped as `Unclassified`, not `Unknown`/blank. (Task 2)
4. **Some holdings priced, some not:** keep the market basis (existing partial-valuation behaviour); never blend cost and market values. (Task 4)
5. **Feature registry fails or is stale:** nav shows only utility links plus a retry; hidden-by-design pages never appear. (Task 5)

---

## File Structure

| File | Responsibility |
|---|---|
| `frontend/src/lib/costAllocation.ts` (new) | Pure functions: cost weights, cost-based sector allocation, basis decision |
| `frontend/src/lib/dashboardView.ts` (new) | Pure function that picks market vs cost data for the dashboard and computes the risk snapshot |
| `frontend/src/lib/navCatalog.ts` (new) | Navigation groups, icons keys, `routeAvailability()` |
| `frontend/src/lib/coreRoutes.ts` | Becomes a thin re-export so existing imports keep working, then is removed in Task 5 |
| `frontend/src/components/layout/Sidebar.tsx`, `CoreFeatureGate.tsx`, `Topbar.tsx` | Consume `navCatalog` |
| `frontend/src/app/dashboard/page.tsx` | Render `dashboardView`, restore `RiskSnapshotCard` |
| `frontend/scripts/test-allocation-basis.mjs`, `test-nav-catalog.mjs` (new) | `node --test` suites |
| `docs/PAGE_STATUS.md` (new) | Result of the page-by-page walk (Task 6) |

---

### Task 1: Untrack the committed virtualenv

**Files:**
- Modify: `.gitignore`
- Remove from index: `.codex_phase11_poetry/` (1,967 tracked files; the folder stays on disk)

**Interfaces:** none.

- [ ] **Step 1: Record the baseline.** Run `git ls-files .codex_phase11_poetry | wc -l`. Expected: `1967`.
- [ ] **Step 2: Untrack it.** `git rm -r --cached -q .codex_phase11_poetry` and add the line `.codex_phase11_poetry/` to `.gitignore`.
- [ ] **Step 3: Verify.** `git ls-files .codex_phase11_poetry | wc -l` prints `0`; `ls .codex_phase11_poetry | head -1` still lists files; `git status --short | head` shows only the deletions and `.gitignore`.
- [ ] **Step 4: Commit.** `git commit -m "chore: stop tracking committed virtualenv"`

---

### Task 2: Cost-based allocation library

**Files:**
- Create: `frontend/src/lib/costAllocation.ts`
- Test: `frontend/scripts/test-allocation-basis.mjs`

**Interfaces:**
- Consumes: `Holding`, `SectorAllocation`, `PortfolioSummary` from `@/types`.
- Produces:
  - `export type AllocationBasis = 'market' | 'cost'`
  - `export const COST_BASIS_LABEL = 'By cost: prices not available yet'`
  - `export function allocationBasis(summary: PortfolioSummary | null): AllocationBasis` returns `'cost'` only when `summary` is non-null and `summary.allocation_available === false`; otherwise `'market'`.
  - `export function costWeightedHoldings(holdings: Holding[]): Holding[]` returns copies, excluding holdings whose `cost_basis` is null/undefined/≤0, each with `market_value = cost_basis`, `market_value_exact = cost_basis_exact ?? null`, `weight = available_weight_pct = share of total cost (percent, 4 dp)`, `market_value_uses_fallback = true`, sorted by cost descending.
  - `export function costSectorAllocation(holdings: Holding[]): SectorAllocation[]` groups the same eligible holdings by trimmed sector (`''`/null → `'Unclassified'`), `value` = summed cost, `weight_pct` = share of total cost, `num_holdings`, `allocation_available: true`, `valuation_complete: true`, sorted by value descending.

- [ ] **Step 1: Write the failing tests** (`test-allocation-basis.mjs`, using the same `load()` helper as `test-upload-asset-class.mjs`), named and asserting:
  - `allocation basis is cost only when backend says allocation unavailable`: `allocationBasis({allocation_available:false})==='cost'`, `{allocation_available:true}` and `null` give `'market'`.
  - `cost weights split 200 and 400 as 33.3333 and 66.6667`: holdings TCS (`cost_basis` 200, sector Technology) and INFY (`cost_basis` 400, Technology) → weights `[66.6667, 33.3333]` (INFY first), summing to exactly `100`.
  - `sector allocation merges by sector and labels blanks Unclassified`: Technology 200 + 400, plus a holding with `sector: '  '` cost 600 → rows `[Technology 50, Unclassified 50]` (tie broken alphabetically).
  - `holdings without usable cost are excluded without NaN`: one holding with `cost_basis: null`, one with `0` → both functions return `[]` and no `NaN` anywhere (`JSON.stringify` contains no `null` weights).
  - `empty input returns empty arrays`.
- [ ] **Step 2: Run to confirm failure.** `cd frontend && node --test scripts/test-allocation-basis.mjs`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement the four exports in `frontend/src/lib/costAllocation.ts`.** Share one internal `eligible(holdings)` filter. Round weights to 4 dp and give any rounding remainder to the largest row so the total is exactly 100.
- [ ] **Step 4: Run tests.** Same command. Expected: all pass.
- [ ] **Step 5: Type-check.** `pnpm run type-check`. Expected: no errors.
- [ ] **Step 6: Commit.** `git add frontend/src/lib/costAllocation.ts frontend/scripts/test-allocation-basis.mjs && git commit -m "feat: cost-based allocation fallback library"`

---

### Task 3: Personal development profile (run the real app locally)

**Files:**
- Create: `scripts/dev_personal.sh`, `docs/PERSONAL_DEV.md`
- Modify: none

**Interfaces:** none (shell script and doc).

- [ ] **Step 1: Read `compose.w9.yml` `api` and `worker` services** and note the worker's start command and required environment.
- [ ] **Step 2: Write `scripts/dev_personal.sh`** that, from the repo root, starts in the background with logs under `.local-runtime/dev-personal/` (git-ignored): the backend on port 8000 (SQLite file `.local-runtime/dev-personal/dev.db`, `APP_ENV=development`, `LOCAL_DB_BOOTSTRAP=true`, `AUTH_ENABLED=true`, `LOCAL_IDENTITY_ENABLED=true`, `SUPABASE_URL=http://identity.invalid`, `PINSIGHT_SYNTHETIC_ONLY=true`, `FRONTEND_URL=http://localhost:3000`), the durable worker with the same environment, and the frontend on port 3000 with `NEXT_PUBLIC_API_URL=http://localhost:8000` and `NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED=true`. Subcommands: `start`, `stop` (kills only PIDs it recorded), `status`. Refuses to run if `backend/.venv` is missing and prints the install command.
- [ ] **Step 3: Verify.** `scripts/dev_personal.sh start`, then `curl -s localhost:8000/health` returns `{"status":"healthy"}` and `localhost:3000/login` shows the two synthetic sign-in buttons. `scripts/dev_personal.sh stop` leaves no process listening on 8000/3000.
- [ ] **Step 4: Document in `docs/PERSONAL_DEV.md`:** the three commands, the synthetic-only warning, and the known limit: prices stay unavailable because external feeds are blocked outside test mode (next plan).
- [ ] **Step 5: Commit.** `git commit -m "chore: personal dev profile script and guide"`

---

### Task 4: Dashboard view model and page wiring

**Files:**
- Create: `frontend/src/lib/dashboardView.ts`
- Modify: `frontend/src/app/dashboard/page.tsx`
- Test: `frontend/scripts/test-allocation-basis.mjs` (add cases)

**Interfaces:**
- Consumes (Task 2): `allocationBasis`, `costWeightedHoldings`, `costSectorAllocation`, `COST_BASIS_LABEL`; existing `computeRiskSnapshot(holdings, sectors, summary)` from `@/lib/risk`.
- Produces: `export interface DashboardView { basis: AllocationBasis; holdings: Holding[]; sectors: SectorAllocation[]; riskSnapshot: RiskSnapshot | null; note: string | null }` and `export function buildDashboardView(input: { holdings: Holding[]; sectors: SectorAllocation[]; summary: PortfolioSummary | null }): DashboardView`. For basis `cost` the holdings/sectors are the cost-based ones and `note === COST_BASIS_LABEL`; for `market` they are passed through unchanged and `note` is `null`. `riskSnapshot` is computed from whichever set is used, and is `null` for zero holdings.

- [ ] **Step 1: Add failing tests:**
  - `view uses cost basis and labels it when prices are unavailable`: three holdings (costs 200/400/400, two sectors), `summary.allocation_available=false` → `basis==='cost'`, `note` equals the label, `riskSnapshot.hhi` equals `0.36` (0.2²+0.4²+0.4²) to 2 dp, `riskSnapshot.top3_weight` is `100`.
  - `view passes market data through unchanged when partially priced`: `allocation_available=true`, `valuation_complete=false` → `basis==='market'`, `holdings` is the same array reference, `note===null` (Review Focus 4).
  - `view for zero holdings has no snapshot`: `riskSnapshot===null`, empty arrays (Review Focus 1).
- [ ] **Step 2: Run.** Expected: FAIL (`buildDashboardView` missing).
- [ ] **Step 3: Implement `buildDashboardView` in `dashboardView.ts`.**
- [ ] **Step 4: Run tests.** Expected: pass.
- [ ] **Step 5: Wire `dashboard/page.tsx`:** call `buildDashboardView` with `usePortfolio()` data; pass `view.holdings`/`view.sectors` to the existing charts and table; show `view.note` as a small amber line above the charts; render `<RiskSnapshotCard snapshot={view.riskSnapshot} loading={loading} compact />` below the allocation section (component already exists at `components/risk/RiskSnapshotCard.tsx`). Keep the existing empty/loading/error branches untouched.
- [ ] **Step 6: Verify in the browser.** Start the current dev servers (`scripts/dev_personal.sh start`, Task 3), import `synthetic_portfolio.csv` as fixture user 1, open `/dashboard`. Expected: sector donut with 6 sectors, top-holdings bar chart with 8 bars, weights column filled, amber label "By cost: prices not available yet", risk card showing HHI and a diversification score. Take a screenshot.
- [ ] **Step 7: Lint and type-check.** `pnpm run lint && pnpm run type-check`. Expected: pass.
- [ ] **Step 8: Commit.** `git commit -am "feat: dashboard falls back to cost allocation and restores risk snapshot"` (add new files explicitly).

---

### Task 5: Navigation catalogue and feature-gated routes

**Files:**
- Create: `frontend/src/lib/navCatalog.ts`
- Modify: `frontend/src/components/layout/CoreFeatureGate.tsx`, `frontend/src/components/layout/Sidebar.tsx`, `frontend/src/components/layout/Topbar.tsx`, `frontend/src/lib/coreRoutes.ts` (delete at the end of the task once nothing imports it)
- Test: `frontend/scripts/test-nav-catalog.mjs`

**Interfaces:**
- Consumes: `FeatureId`, `FeatureHealth` from `@/types`.
- Produces:
  - `export interface NavItem { href: string; label: string; feature: FeatureId; icon: string; badge?: 'BETA' }`
  - `export const NAV_GROUPS: Array<{ label: 'Core' | 'Secondary'; items: NavItem[] }>` with the July order: Core = Market `/market` (market_data), Dashboard `/dashboard` (portfolio_core), Holdings `/holdings`, Fundamentals `/fundamentals` (fundamentals), Risk `/risk` (risk_quant), Changes `/changes` (history); Secondary = Simulate `/simulate` (portfolio_core), Optimize `/optimize` (risk_quant), Peers `/peers` (fundamentals), News `/news` (news), Watchlist `/watchlist` (watchlist), My Portfolios `/portfolios` (portfolio_core), Upload `/upload` (upload_import), Advisor `/advisor` (advisor).
  - `export const UTILITY_ROUTES: NavItem[]` containing `/account` (portfolio_core).
  - `export type RouteAvailability = { state: 'available' } | { state: 'unavailable'; reason: string }`
  - `export function findNavItem(pathname: string): NavItem | undefined` (exact match or `pathname.startsWith(href + '/')`).
  - `export function routeAvailability(pathname: string, byId: Map<FeatureId, FeatureHealth>, registry: { loading: boolean; error: string | null; stale: boolean }): RouteAvailability` returns `unavailable` when the path is not in the catalogue, the registry errored or is stale, the feature is missing, or its status is `disabled`/`unavailable` (using the feature's `reason` when present); `degraded` and `enabled` are `available`. While loading, returns `unavailable` with reason `'Checking availability'`.
  - `export function visibleNavGroups(byId: Map<FeatureId, FeatureHealth>): typeof NAV_GROUPS` filters out items whose feature is missing, `disabled` or `unavailable`, and drops empty groups.

- [ ] **Step 1: Write failing tests** (`test-nav-catalog.mjs`):
  - `every catalogue href has a page file`: for each item, `src/app/<href>/page.tsx` exists.
  - `hidden-by-design features never appear`: no item has feature `broker_sync`, `screener`, `ai_chat` or `legacy_frontier`; no href is `/brokers`, `/screener`, `/ai-chat`, `/frontier`, `/debug`.
  - `degraded is available, disabled is not`: features `risk_quant: degraded` → `/risk` available; `risk_quant: disabled` → unavailable with the feature's reason.
  - `unknown path is unavailable`: `/brokers`, `/does-not-exist`.
  - `account stays reachable`: `/account` is available when `portfolio_core` is enabled.
  - `registry error or stale blocks pages but visibleNavGroups still filters`: `routeAvailability('/dashboard', map, {error:'x'...})` unavailable (Review Focus 5).
  - `nested paths resolve`: `findNavItem('/portfolios/3')` is My Portfolios.
- [ ] **Step 2: Run.** `node --test scripts/test-nav-catalog.mjs`. Expected: FAIL.
- [ ] **Step 3: Implement `navCatalog.ts`.**
- [ ] **Step 4: Run tests.** Expected: pass.
- [ ] **Step 5: Refactor the three components to use `navCatalog`:** `CoreFeatureGate` calls `routeAvailability` (keep its existing copy and Retry/Dashboard/Log out controls); `Topbar` uses `findNavItem(pathname)?.label`; `Sidebar` renders `visibleNavGroups` with group headings "Core"/"Secondary" and `lucide-react` icons chosen by `item.icon` key. Then delete `coreRoutes.ts` after `git grep coreRoutes frontend/src` shows no imports.
- [ ] **Step 6: Lint, type-check, tests.** `pnpm run lint && pnpm run type-check && node --test scripts/test-nav-catalog.mjs scripts/test-allocation-basis.mjs`. Expected: all pass.
- [ ] **Step 7: Verify in the browser** (after Task 5): sidebar shows two groups with 14 links; `/risk` renders the Risk page instead of "deferred"; `/brokers` still shows "Feature unavailable". Screenshot both.
- [ ] **Step 8: Commit.** `git commit -m "feat: grouped navigation driven by feature registry"`

---

### Task 6: Page-by-page status walk

**Files:**
- Create: `docs/PAGE_STATUS.md`

**Interfaces:** consumes the running profile from Task 3.

- [ ] **Step 1: Import `synthetic_portfolio.csv`** as synthetic user 1 through the upload page; wait for the worker; confirm the saved portfolio appears in the portfolio picker.
- [ ] **Step 2: Visit each of the 14 catalogue pages plus `/account`.** For each record: loads without a console error (yes/no), what the user sees (data / honest "unavailable" message / blank / crash), and the first console error text if any. Use `read_console_messages` with `onlyErrors`.
- [ ] **Step 3: Write `docs/PAGE_STATUS.md`:** a table (page, status, evidence, likely cause, which later plan fixes it). Do **not** fix pages in this plan except a crash that blocks the whole shell.
- [ ] **Step 4: Run the whole check once.** `pnpm run lint && pnpm run type-check` and all `node --test` suites from Tasks 2, 4 and 5. Expected: pass.
- [ ] **Step 5: Commit.** `git commit -m "docs: page-by-page status of restored routes"`

---

## Next plans (not in scope here)

1. **Prices and analytics data:** a licensed/approved market-data source (or an explicit, local-only personal feed) so Risk, Fundamentals and Simulate get real numbers; fix July's optimizer error and the dividend-yield units; accept `.xls` and multi-sheet uploads using the owner's real files.
2. **Metrics and hover help:** top-5 holdings table, tooltips for the metrics that lack them (Sortino, alpha, tracking error, information ratio, downside deviation, correlation), XIRR/CAGR design (needs transactions), and the Action Center and advisor panel back on the dashboard (spec §6).
3. **Zerodha in the main app,** then multi-broker route (smallcase Gateway or Zerodha multi-user approval).
4. **Hosting in India, identity provider, market-data licence, privacy and terms.**
