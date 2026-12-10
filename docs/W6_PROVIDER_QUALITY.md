# W6 provider normalization and data quality

Status: IMPLEMENTED; final regression/CI verification in progress. Stacked on
verified W5; existing W4 and W5 drafts remain preserved and unmerged.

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
