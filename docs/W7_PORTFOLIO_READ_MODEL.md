# W7 portfolio read model and calculations

Status: CI_VERIFIED. W7 implementation and regression checks pass; draft #58
review, merge and post-merge attachment remain pending.
Current cross-stage evidence: [W0–W7 stocktake](audits/W0_W7_STOCKTAKE.md).
Stacked on verified W6; W4, W5 and W6 remain preserved as unmerged draft PRs.
Exact-head CI and review evidence are maintained on the separate W7 draft PR.

## Read boundary

`PortfolioReadService.read_bundle` is the R1 storage/read boundary. Uploaded-mode
`/api/v1/portfolio/full`, `/portfolio/`, `/portfolio/summary` and `/portfolio/sectors`
all use it. Advisor context reuses its ledger; optional advisor history/risk work
stays outside the R1 response. The core performs no provider, history, snapshot,
risk or quant computation. Fundamentals metadata only reports stored normalized
availability, without retrieving metrics from an external service.
Synthetic profile and fundamentals availability require the same opted-in test
profile as synthetic prices; restarting in development/offline operation does
not turn persisted fixture observations into available financial inputs.

The read captures one owner, portfolio, accepted revision and latest job run.
PostgreSQL shared locks follow the writer's owner → portfolio order and remain
held until the read transaction closes. An owner lock makes active-portfolio
selection stable even when activation begins before the read; a blocked read
cannot mistake a changed active row for an empty portfolio. Concurrent refresh,
activation, deletion and fenced provider publication wait for this snapshot.
Legacy unowned reads share the existing legacy import advisory lock and only
see unowned portfolios. Disabled owners cannot read through this boundary.

Accepted `HoldingRevision` quantities, average costs, currencies and source
annotations supply the position ledger. The mutable holding projection must
match immutable accepted fields or the request fails closed. Accepted file
classification wins; otherwise only a normalized profile from the current run
can supply classification. Old projection metadata cannot masquerade as a new
provider result. Legacy portfolios without a revision are explicitly labelled
`legacy_projection`; the read never manufactures a revision or source evidence.
Existing legacy backfills retain `source_kind: legacy_db_snapshot`, so captured
database annotations never claim to come from an original uploaded file.

All four endpoints accept optional `portfolio_id`, `revision_id` and
`expected_read_token`. Explicit unowned selection returns 404. A stale revision,
observation token, ambiguous active selection or inconsistent stored projection
returns a safe 409. The current revision is the only selectable revision; this
is not a historical valuation API. The token identifies the selected financial
state independently of the response clock. The full bundle is the preferred
single coherent response; clients stitching separate responses can pin both
revision and token. The frontend's existing API boundary supports these options.

Reads use the existing transaction-local database lock/statement budgets.
Contention times out as a safe 503 with `Retry-After: 1`; retries perform a fresh
selection. No raw SQL, provider payload or private input appears in this error.

## Financial methodology: `positions_decimal_v1`

Supported valuation currency is INR. No FX conversion or currency default is
performed. Decimal inputs come from the canonical accepted number representation;
calculations use a private 60-digit decimal context and `ROUND_HALF_UP`. Existing
W4 import precision limits and saved payloads remain unchanged.

For each position:

1. `cost = round_half_up(quantity × reported average cost, 2)` for INR positions.
2. `value = round_half_up(quantity × usable observed price, 2)` when W6's trust,
   currency and freshness policy permits the observation.
3. `unrealized P&L = rounded value − rounded cost` when both are available.
4. `position price return = round_half_up(P&L / rounded cost × 100, 4)` when
   rounded cost is positive; zero rounded cost has no percentage return.

This is a price-to-average-cost position return. It excludes dividends, fees,
tax, cash flows, corporate-action adjustments and currency conversion, and is
neither annualized nor time-weighted. A reported file price retains its recorded
time and source; this methodology does not upgrade it to a verified market quote.

Aggregate cost and value sum the already rounded position amounts, so displayed
paise reconcile. Aggregate P&L is available only with complete usable coverage
and supported currencies. Partial value is the explicitly labelled available
subset with priced/missing counts and two-decimal count coverage. A completely
unpriced portfolio has null value; an empty portfolio has an explicit zero
ledger, zero coverage and no return percentage. Valid tiny positions can round
to zero paise; they do not gain an invented percentage or allocation denominator.
Foreign or unknown currency withholds aggregate cost, as well as that position's
valuation and P&L. Missing prices never become zero or average cost.

Money and return fields ending in `_exact` are authoritative decimal strings
(two decimal places for INR amounts, four for return percentages). Numeric
aliases remain for compatibility and graph coordinates; clients must use exact
strings to display or sum amounts beyond binary-number precision. Core summary,
holdings and sector displays use exact paise, including large values, negative
amounts, sorting and footer totals. Unit prices retain up to four decimals and
quantities retain accepted precision. Preview/filter footers explicitly total
only displayed positions and do not claim the whole portfolio's allocation.

Allocation uses the available rounded-value denominator. Integer largest
remainders distribute 1,000,000 units of 0.0001 percentage points with accepted
ordinal as the stable tie break. Available holding shares sum to 100.0000%; sector
shares sum those same holding units. Whole-portfolio holding `weight` stays null
when coverage is partial; `available_weight_pct` and sector `weight_basis` identify
the available subset. Sectors with no priced position are omitted from allocation,
while their positions and missing counts remain in the full holdings/summary.
When the rounded denominator is zero, `allocation_available` is false. UI labels
make the available-value denominator explicit.

## Provenance and reconciliation

Summary, holdings, sectors and bundle metadata carry the same read provenance:
portfolio/revision/job IDs, revision number, accepted and read times, usable price
timestamp range, source/quality counts, position source, methodology, rounding
and read token. Individual prices retain their W6 observation and timestamp
meaning. Sectors additionally expose their own price source/quality counts,
timestamp range and classification sources.

`consistency` compares the exact summary value with the sum of exact holding and
sector values before a response is constructed. A mismatch fails the read. The
bundle always returns `risk_snapshot: null` and explicitly defers history, risk
and quant. Optional enrichment cannot hold a fully priced core in an enriching
or incomplete state. Durable job progress remains available through W5's APIs.

No database schema or dependency change is required. Original source bytes,
accepted revisions, W5 job receipts and W6 observation contracts are preserved.
Legacy deferred analytical helpers retain their separate methodology; they are
not added to R1 by this step. W8 browser journeys and W9 release rehearsal remain
open; this stage authorizes no merge, deployment or customer-facing feed.

## Verification

From the repository root with the locked backend environment:

```text
python scripts/check_workable_core.py --stage w7
python scripts/check_w7_read_model.py
python scripts/local_runtime.py up
python scripts/local_runtime.py check
python scripts/check_local_identity.py
```

The W7 gate includes Ruff, the full backend suite and the W4/W5/W6/W7 disposable
PostgreSQL rehearsals. W7 uses two real API processes, CSV/XLSX fixtures, exact
large/tiny amounts, partial/stale coverage, endpoint identity, ownership, refresh,
activation and provider-publication races, lock timeout/recovery, legacy import
locking, corrupt revision/projection refusal, restart and read-only persistence.
Unit fixtures cover deterministic rounding, exact large return percentages,
allocation remainders, invalid inputs, stable clocks/tokens and bounded query
counts for 100 positions. Frontend SSR/request/decimal checks, frozen-toolchain
checks, production build, type checking, lint and generated contracts are required.
CI retains only the allowlisted sanitized `.local-reports/w7.json`, including
source identity and proof-process/database cleanup.

## Local completion evidence — 2026-12-10

Clean implementation `c7bab6085a640c4730d7aaed41f9125831095ede` passed the full
W7 gate: **1,760 backend tests**, Ruff, all **18 W4**, **24 W5**, **15 W6** and
**14 W7** PostgreSQL checks. All four native reports identify tested tree
`23a1fa6e2b973d77d7b628181324fb21162018f6`, clean tracked source before/after
and removed proof databases/processes. The 32 existing backend warnings remain.

Pinned Node 24.19.0/pnpm 11.15.1 passed all **139 frontend regression checks**,
including **35 upload/job/price/ledger UI and request checks**, production build,
type checking and lint. Three existing hook warnings remain. Fourteen root
license-tooling checks passed. Generated OpenAPI/TypeScript contracts and
whitespace checks are current. W1 readiness, repeat seed, database/worker restart
and outage checks passed on the refreshed implementation; W2 two-account
identity isolation passed. The existing synthetic runtime volume was retained.

CI repeats security, dependency, license, migration/startup, Linux resource and
W1–W7 acceptance checks on the final PR head. Its exact commit/tree, results and
downloaded report evidence belong on the PR to avoid stale SHA claims here.
W8 browser journeys and W9 release acceptance remain open. No merge, deployment
or external customer feed is enabled by this completion.
