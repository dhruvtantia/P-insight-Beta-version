# Portfolio Data Provenance

Portfolio `source` is the route by which positions entered the app. It is not
proof that their contents are real. `data_classification` is a separate,
non-null trust label:

| Classification | Meaning | Assigned by |
|---|---|---|
| `synthetic` | Deliberate demo/test positions | Explicitly guarded local seed or existing `source=mock` migration |
| `user_supplied` | File upload or manual entry; contents not independently verified | Upload/manual command |
| `broker_reported` | Positions returned by a broker connector; contents not independently verified | Successful broker sync transaction |
| `unknown` | Existing or unsupported origin not yet classified | Migration/default; never silently promoted |

The UI shows the classification separately from the source on the dashboard
and portfolio management screens. An empty or unrecognized source is labelled
unknown, never mock or live. Market price and fundamentals provenance is a
different field: it must identify the provider, timestamp, and quality state.
On holding reads, `data_source` describes the displayed price, not whether
the position is real. A missing price is `unavailable`; CSV, broker-reported,
live and stored prices retain distinct labels. The portfolio bundle's
`summary.data_source` and `meta.mode` identify the data-provider route, while
`meta.data_classification` identifies the trust label for positions.
Do not infer real holdings from a plausible ticker, company name, positive
price, filename, or the word `uploaded`.

The migration labels only rows already marked `source=mock` as synthetic.
Other existing rows remain unknown. The isolated W1 seed is guarded by its
synthetic-only runtime profile and stamps `source=mock` plus `synthetic`.
Running that seed again relabels only rows with its exact fixture identity and
description. It does not overwrite unrelated portfolios or holdings. The
normal database bootstrap does not seed a demo portfolio, and the public
`mode=mock` data-provider route remains disabled.

## Static Reference Data Still Present

Static reference data is not a user's portfolio, but it can become stale:

- `frontend/src/data/stockList.ts` contains autocomplete suggestions. Search
  still uses them, but selection now commits only a ticker; its hardcoded name
  and sector no longer become watchlist or simulation facts.
- `backend/app/ingestion/sector_enrichment.py` contains static sector/name and
  industry mappings. Results must retain their `static_map` or equivalent
  provenance and must not be labelled provider-verified.
- `backend/app/data_providers/live_provider.py` contains a curated peer map.
  The peer response identifies `static_curated_map`; it is not live discovery.
- `backend/app/api/v1/endpoints/market.py` has a fixed ticker universe for
  market movers, and the market page has fixed news-query tickers. Neither is
  an authoritative current index-membership feed.
- `backend/app/data_providers/mock_provider.py` and the synthetic benchmark
  generator remain for explicit test/demo use. They must not be selected as a
  silent fallback for uploaded or live modes.

W6 should replace stale ticker/sector/peer/index reference tables with
provider-backed, dated datasets and rights/retention review. Until then,
surface static provenance and unsupported/missing values honestly. This
contract does not certify the accuracy of market data or classify every old
synthetic portfolio automatically. A separate, reviewed operation is needed
to mark any older `unknown` rows as synthetic in a particular local database.
