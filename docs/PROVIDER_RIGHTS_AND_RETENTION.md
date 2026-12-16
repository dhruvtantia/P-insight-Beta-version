# Provider rights and retention boundary

Reviewed for the W6 local/synthetic implementation on 2026-12-10. No external
customer-facing feed is approved or enabled. This is an implementation record,
not a licence grant or a legal opinion.

| Source | Allowed W6 use | Retention and display assumption |
| --- | --- | --- |
| User-uploaded INR file | Private owned accepted positions and reported prices | Source and observations follow the portfolio/revision ownership and deletion boundary; recorded time does not assert a market quote time. No redistribution entitlement is inferred. |
| Deterministic local fixture | Explicit opted-in tests, with every value labelled synthetic | Synthetic observations may persist in the isolated test database; acceptance removes its proof databases/processes. No customer portfolio or market-data claim. |
| Personal local feed (Yahoo Finance via yfinance) | Owner's own machine only: `PERSONAL_LOCAL_FEED_ENABLED` with `APP_ENV=development`, SQLite and `JOB_PROVIDER_MODE=personal`; synthetic tickers unless the owner approves a real portfolio | Daily closes stored in the local dev database as source `personal_feed` (unverified). No customer display, no shared or production database, no redistribution. Yahoo's terms limit this to personal use; it cannot back a launch. |
| External market vendors | Mocked integration tests only | No customer display, storage, redistribution, retention period or regional processing is approved. No raw provider payload or credential enters normalized storage. |

The [yfinance project](https://github.com/ranaroussi/yfinance) distinguishes its
software from Yahoo's data and directs users to the applicable data terms; its
stated personal/research use does not establish this product's rights. The
[FMP terms](https://site.financialmodelingprep.com/terms-of-service), effective
2026-11-17 when checked, distinguish personal use from commercial/enterprise
arrangements and restrict redistribution/display. An API key or an open-source
software licence therefore cannot enable a customer feed in this implementation.

`EXTERNAL_PROVIDER_INTEGRATION_ENABLED` defaults to false and is rejected outside
`APP_ENV=test`. Network entry points also check that guard at runtime;
`LIVE_API_ENABLED=true` does not override it. Existing external adapter tests use
an explicit pytest integration marker and mocked transports. The owned uploaded
provider reads normalized stored data and never proxies request-time vendor calls.
The default market overview bypasses cached external values and returns unavailable.

Before any later customer-facing integration, record the actual contract and
exchange coverage, authorized display/derived uses, attribution, freshness and
corporate-action semantics, rate/concurrency limits shared across workers,
permitted storage/backup/retention/deletion, processors and India-region handling.
The owner must separately approve any purchase or deployment. None is required
or implied by completing W6's local provider contract. No external integration
was called or enabled to obtain W6 acceptance evidence.
