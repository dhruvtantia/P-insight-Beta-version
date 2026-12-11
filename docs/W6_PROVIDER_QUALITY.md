# W6 provider normalization and data quality

Status: CI_VERIFIED. W6 implementation and regression checks pass; draft #57
review, merge and post-merge attachment remain pending.
Current cross-stage evidence: [W0–W7 stocktake](audits/W0_W7_STOCKTAKE.md).
Stacked on verified W5; existing W4 and W5 drafts remain preserved and unmerged.
Exact-head CI and review evidence are maintained on the separate stacked W6 draft PR.

## Contract

Six adapter capabilities return a closed observation: instrument resolution,
profile, price, fundamentals, peers and per-instrument history. Every observation
contains ticker, typed value or null, currency, unit, UTC as-of/recorded timestamp,
timestamp meaning, normalized source, per-instrument coverage and quality.
Missing values have zero coverage and null value. Known values require a valid
unit/currency/timestamp. Non-finite/boolean/zero prices, wrong units, foreign
currencies, mismatched tickers/capabilities and unknown/raw fields fail closed.
The initial fundamentals contract is a P/E multiple, not an unspecified metric
bag. Live eligibility and corporate-action normalization are never inferred from
a syntactically valid uploaded ticker.

Observation and peer identifiers retain the supported import symbol alphabet,
including ampersands, underscores, hyphens and BSE qualifiers, within the same
20-character bound. A symbol accepted in preview must also persist and remain
readable through provider stages; this does not establish market eligibility.

The offline adapter records unavailable capabilities honestly. A guarded local
fixture supplies fixed labelled observations, including missing, stale, failed,
unsupported and malformed foreign-currency scenarios. External feeds remain
unapproved and disabled; [rights and retention](PROVIDER_RIGHTS_AND_RETENTION.md)
records the source-specific assumptions and the test-only integration boundary.

Each adapter has finite timeout, attempt/backoff, rate and concurrency budgets.
A timed-out request retains its execution slot until exit and opens a circuit;
subsequent calls cannot spawn more blocked work. W5's independent child wall,
CPU/memory and parent-death guards remain the outer hard limit. Instrument count
and serialized result size are bounded. Large accepted imports remain intact
and receive partial provider coverage. A distributed provider/account limiter
is required before a live multi-worker feed can be enabled; none is enabled now.

## Persistence and ownership

Migration `e14b508c729a` adds normalized observations keyed by owned portfolio,
revision and accepted source or fenced job/stage. Existing rows are preserved;
legacy quotes never gain invented currency or timestamps. Uploaded-price
observations commit with acceptance, even when enrichment is disabled. Provider
observations commit with W5 stage receipts and projections, never in a provider
thread. Retry/refresh select only current revision/latest-run observations, while
accepted uploaded prices remain available as an explicitly reported alternative.
Duplicate delivery cannot duplicate observations. Deletion removes owned rows
before source/job references, including on SQLite without FK enforcement.

The observation API is `GET /api/v1/portfolios/{id}/observations`, with bounded
pagination and optional capability filter. It requires the portfolio's owner,
returns current revision/run data and remains available when history is deferred.
Exhausted price attempts persist a safe `provider_failed` observation. Raw payloads,
keys, exception messages and vendor-specific identifiers are not normalized DTOs.

## Prices and totals

Owned reads use stored observations. Supported file prices are
`uploaded_current_price`, source `uploaded`, INR/share, with the acceptance's
recorded time; they never claim a verified market quote time. Legacy values
without sufficient provenance remain unverified and unavailable. Stale values
retain their provenance for display but do not support current valuation.
Unsupported or unknown currencies never silently default to INR.

Missing prices do not become zero or average cost. Holding market value/P&L are
null when a usable price is absent. Summary value may contain the available INR
subset only with explicit priced/missing counts, coverage and `valuation_complete`;
zero priced holdings return null value. Whole-portfolio P&L and holding weights
require complete price coverage. Unsupported currency also withholds aggregate
cost. Partial bundles omit concentration risk instead of inventing a risk score.
Since-purchase responses follow the same price trust and coverage policy.
Snapshot cost-basis fallback remains a separately labelled historical contract;
W7 owns exact decimal/rounding/read-model methodology and further R1 consolidation.

The UI shows source, currency/unit, timestamp meaning and quality next to every
core holding price. Partial summary cards identify the available subset and its
coverage; null values render an em dash without false gains/losses. Generated
OpenAPI and TypeScript contracts reflect nullable totals and normalized metadata.

## Verification

Run with the locked backend environment from the repository root:

```text
python scripts/check_workable_core.py --stage w6
python scripts/check_w6_providers.py
```

The gate includes full backend tests/Ruff and the W4, W5 and W6 disposable
PostgreSQL rehearsals. W1 runtime/W2 identity and pinned frontend build, type,
lint and UI/request tests remain required. W6 independently exercises prior/fresh
migration, offline preservation, deterministic failure states, all six capabilities,
partial math, malformed currency, ownership, restart/replay, bounds, timed-out
workers, supersession, acceptance rollback, deletion and unverified legacy quotes.
Only sanitized status/source/cleanup evidence is retained in `.local-reports/w6.json`.
No merge, deployment, feed purchase or real customer data is authorized.

## Local completion evidence — 2026-12-10

Clean implementation `5bd983d4a8542145f7e58991d5b651075ab29160` passed the
complete W6 gate: **1,723 backend tests**, Ruff, all **18 W4** import checks,
**24 W5** durable-job/process checks and **15 W6** provider checks on real
disposable PostgreSQL databases. All three native reports identify tested tree
`058c694081e010ff41089d832a34ee5feac58dfb`, confirm unchanged tracked source
and successful cleanup. The 32 existing backend deprecation warnings remain.

Pinned Node 24.19.0/pnpm 11.15.1 passed all **128 frontend regression checks**,
including **24 upload/job/price UI and request checks**, production build, type
checking and lint. Three existing hook warnings remain. W1 runtime readiness,
repeat seed, database/worker restart and outage checks pass, as does W2's
two-account identity isolation. Generated API contracts and whitespace checks
are current. CI additionally verifies Linux process/resource guards, security,
dependency integrity and migration/startup on the exact PR head. No external
customer feed, merge or deployment is enabled by this stage. W7–W9 remain open.
