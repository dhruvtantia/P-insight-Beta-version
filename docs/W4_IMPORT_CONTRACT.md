# W4 Import Contract — v1

Status: CI_VERIFIED — W4 v1 implementation and local acceptance checks pass;
draft PR #54 review, merge and post-merge attachment remain pending.
Current cross-stage evidence: [W0–W7 stocktake](audits/W0_W7_STOCKTAKE.md).
Scope: standalone synthetic/local INR Indian-equity/ETF import. W5–W9 remain separate stages.
The existing draft [PR #54](https://github.com/dhruvtantia/P-insight-Beta-version/pull/54)
contains the implementation. Merge, deployment, paid services and real customer data are not authorized.

## Stage exit criteria

| W4 requirement | Implementation and acceptance evidence |
| --- | --- |
| Configured file/table/encoding/decompression limits | Shared byte/CSV/ZIP/XML preflight, ingress middleware and disposable parser worker; resource tests and Linux guard rehearsal |
| Explicit business-field contract | Numeric scale/magnitude, calendar dates, INR units, Equity/ETF declarations, exchange/identifier and duplicate rules below |
| Pure parsing | Bytes in, dataframe/classification out; no temporary upload or shared CSV file and no provider calls during acceptance |
| Preview/confirm parity | Shared loader, mapping validator and row classifier; committed CSV/XLSX golden fixtures and matching accepted revisions |
| Bounded diagnostics and digest | Complete counts; first six preview rows, at most 20 error/warning rows, 64-character rejected ticker labels, SHA-256 of original bytes |
| Retry-stable confirm | One canonical command and transactional receipt for every HTTP wrapper, including refresh; identical retries return the saved result or 409 |
| Private revision-owned source | Original bytes, source metadata, accepted holding payloads and receipt commit atomically; owner-scoped digest/size-checked reads |
| Explicit compatibility wrappers | Legacy confirm, simple upload and refresh delegate to the canonical command; new wizard uses V2 and preserves its reviewed command when retrying |

## Supported table and field policy

Only UTF-8 CSV (optional BOM) and single-worksheet XLSX are supported. Other
encodings, legacy XLS and multi-sheet files fail. Headers must be unique,
nonempty text after trimming. CSV records must have the header's width.
Quoted commas, multiline quoted fields and blank physical lines are supported.
Unmapped ordinary columns are ignored after structural/resource validation;
recognized currency, asset-class, exchange and unit declarations are validated
even when omitted from a custom mapping.

Required fields are ticker, quantity and average_cost. Optional fields are
name, current_price, asset_class, sector, industry, purchase_date and notes.
A missing name uses the normalized ticker. Missing sector/industry/prices
remain unavailable; enrichment is not guaranteed.

| Field | Accepted values |
| --- | --- |
| quantity | Positive shares/units; up to six decimal places and 1,000,000,000,000 units |
| average_cost | Positive INR per share/unit; up to four decimal places and INR 1,000,000,000 |
| current_price | Same price units/scale/magnitude, nonnegative; explicit blank/missing placeholders remain null |
| purchase_date | Valid Gregorian calendar date, normalized to YYYY-MM-DD; ISO/compact ISO, unambiguous numeric dates and English named months are supported |
| asset_class | Equity or ETF; documented aliases including stock/eq and exchange-traded fund normalize to those values |
| text | ticker 20, name 150, sector 100, industry 150 and notes 2,000 characters |
| filename | Original basename up to 255 characters, with no path separators, unsupported controls or bidi overrides |

Numeric cells accept bounded ASCII decimal/scientific syntax and valid Indian
or Western grouping. Prices may have one INR/₹/Rs prefix; quantities may not.
Foreign currencies, lots, paise, percentages, scaling and unknown unit annotations
are rejected. Trailing zeroes do not consume semantic scale. No rounding or
conversion is performed. A decimal must survive canonical float/JSON
representation unchanged, including exact integral units; raw XLSX numeric
lexemes are checked before openpyxl can round them. The persisted JSON/float
round trip is verified on PostgreSQL. Exact-decimal portfolio arithmetic and
valuation methodology belong to W7; W4 preserves accepted position inputs.

Date grammar is locale-independent and accepts the full valid calendar range;
the supported year range is 0001–9999.
there is no implicit current-date cutoff or historical/as-of inference.
Ambiguous day/month input, invalid dates, nonzero times and timezone details
are rejected. Native Excel dates must represent a whole calendar day; the
fictitious 1900 serial day 60 and the unsupported 1904 workbook date system fail.
Native ISO date cells are validated before the workbook library can discard
submicrosecond or timezone information.

Supported declared class headers are asset_class, asset_type, security_type,
instrument_type, security_class, instrument_class and fund_category, with
case/separator normalization and trailing bracket/parenthesis decorations.
Blank declarations use the displayed Equity assumption. Unknown or conflicting
declared classes fail. This is source classification, not instrument eligibility
verification. Broker execution product metadata is not inferred to be an asset class.

Supported declaration vocabularies live in
[asset_class.py](../backend/app/ingestion/asset_class.py),
[currency.py](../backend/app/ingestion/currency.py),
[units.py](../backend/app/ingestion/units.py) and
[identifiers.py](../backend/app/ingestion/identifiers.py).
Declaration columns are reserved from financial-field auto-detection and cannot
be remapped to a different role to hide their meaning. Custom mappings otherwise
declare the role of an unannotated source column; arbitrary broker prose is not guessed.

## Exchange, identifier and duplicate policy

Symbols use uppercase ASCII letters/digits, ampersand, underscore and hyphen,
with a maximum canonical length of 20. Surrounding spaces and case normalize.
NSE prefixes and .NS normalize to the bare NSE symbol; BSE prefixes, .BO/.BSE,
BSE-labelled ticker headers and BSE exchange declarations retain the .BO
qualifier. Conflicting qualifiers, combined NSE/BSE identifiers, foreign
suffixes/exchanges, Bloomberg-style qualifiers, Unicode/control tickers and
unsupported syntax fail.

Indian ISIN-shaped values require the 12-character structure and modulus-10
check digit. Foreign/invalid ISINs fail. Valid Indian ISINs retain their original
identifier and a warning that exchange-symbol lookup may be unavailable.
The structure/check-digit rule follows the [ANNA identifier description](https://anna-web.org/identifiers/).
A checksum does not establish issuance, eligibility, tradability or a provider
mapping. Those checks belong to W6; import never fabricates a resolution.
Unqualified symbols use the NSE convention, which is a declared assumption.

Repeated valid canonical identifiers reject the file; rows are never silently
aggregated. An invalid duplicate row is reported as invalid and does not hide
one valid position. Duplicate aliases such as NSE:TCS, TCS.NS and tcs therefore
collide before persistence.

## Workbook and resource profile

| Configuration | Default |
| --- | --- |
| UPLOAD_MAX_FILE_BYTES | 10 MiB |
| UPLOAD_MAX_ROWS / UPLOAD_MAX_COLUMNS / UPLOAD_MAX_CELLS | 10,000 / 64 / 250,000 |
| UPLOAD_MAX_WORKSHEETS / UPLOAD_CSV_ENCODING | 1 / utf-8-sig (closed v1 profile) |
| UPLOAD_MAX_HEADER_CHARACTERS / UPLOAD_MAX_CELL_CHARACTERS | 256 / 32,768 |
| UPLOAD_MAX_ARCHIVE_MEMBERS / UPLOAD_MAX_EXPANDED_BYTES | 256 / 40 MiB |
| UPLOAD_MAX_XML_DEPTH / UPLOAD_MAX_XML_ELEMENTS | 64 / 500,000 |
| UPLOAD_MAX_MULTIPART_OVERHEAD_BYTES | 128 KiB in addition to the file cap |
| UPLOAD_MAX_CONCURRENT_REQUESTS / UPLOAD_QUEUE_TIMEOUT_SECONDS | 2 per API process / 2 seconds |
| UPLOAD_BODY_TIMEOUT_SECONDS / UPLOAD_PARSE_TIMEOUT_SECONDS | 30 / 15 seconds |
| UPLOAD_DB_LOCK_TIMEOUT_SECONDS / UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS | 5 / 15 seconds (transaction-local PostgreSQL budgets) |
| UPLOAD_PARSER_MEMORY_MB / UPLOAD_ISOLATE_PARSER | 1,024 MiB / true |

The ingress guard bounds declared and chunked bodies before multipart spooling,
limits concurrent upload requests, and rejects malformed lengths or slow bodies.
Busy capacity returns 429, a body timeout 408, resource-limit breaches 413,
unsupported/malformed table input 422, malformed multipart transport 400, and a retry/version conflict 409.
Database lock/statement contention is bounded and returns a retryable 503;
the same command can recover after contention clears without partial writes.
Upload request-validation responses omit raw field values and cap their details.

XLSX ZIP members must have unique exact names, canonical relative forward-slash
paths, supported stored/DEFLATE compression and no encryption. Every member,
including ignored parts, streams through size/CRC/header checks without extraction.
All XML parts have depth/node/attribute bounds and reject DTD/entity declarations
and external relationships. Macros/external workbook links are unsupported.
CRC is an integrity check, not authentication.

A streaming XML pass validates ordered, unique row/cell coordinates and observed
grid limits before openpyxl can allocate a sparse grid. Untrusted dimensions
cannot hide out-of-range cells, duplicate rows or formulas. Raw numeric values
are checked before conversion. Cells must contain values; formula caches, shared/
array formulas and formulas in unmapped columns are rejected. Literal text
starting with equals remains text. Supported direct-cell numeric/calendar/simple-INR
formats are enumerated in excel_formats.py. Unsupported row/column/default/
conditional formats, merged cells and ambiguous styles fail closed. Intact
unused named styles and ignored package parts do not become holding values.

Worksheet parts are resolved from internal package relationships before their
contents are inspected. Absolute and relative package targets receive identical
raw-value and structure checks, including nonstandard paths or extensions;
worksheet roots must be valid and targets must remain within the package and
exist. Worksheet parts cannot alias the reserved `.rels` relationship extension,
regardless of case. A worksheet filename is never used to bypass preflight.
Workbook sheet IDs must resolve to unique, direct worksheet relationships and
the inspected targets. Mislabelled relationships, malformed workbook/relationship
roots and repeated raw values inside a cell are rejected. Declared XML parts are
inspected regardless of extension; explicit part types override extension defaults.
The validated XLSX is read with openpyxl explicitly, preserving the same package
selection and preventing a second library's format guess from changing readers.

Each production-default parse runs in a fresh process, with a wall-clock deadline
and termination/reaping on cancellation or failure. Linux additionally enforces
address-space and CPU limits before loading parser libraries. Linux is the
acceptance runtime for hard memory/CPU caps; macOS development retains isolation
and the wall-clock deadline. A network-disabled Linux container rehearsal
verified both normal parsing and denial of an oversized virtual allocation.
Process/host-wide cgroups, proxy/TLS/header limits and hosted capacity remain W9
operational controls, not claims about a purchased or deployed service.

## One canonical command and private transaction

Authenticated callers of every confirm/compatibility/refresh route send the
preview source_digest and a stable import_command_id. IDs are at most 128
ASCII characters. Mapping JSON is limited to 32 KiB UTF-8 and rejects duplicate
decoded keys, unknown roles, duplicate source selection and missing columns.
Digest/key validation precedes writes. Auth-disabled local compatibility derives
a deterministic key when evidence is omitted; repeated requests remain safe.
It is forbidden as a staging/production identity mode.

The canonical command fingerprints the source bytes, filename, effective mapping,
accepted payloads, refresh target and optional expected revision. Reusing a key
with changed input returns 409. Receipts are unique per owner scope/key; separate
owners can use the same key independently. Create/refresh and deletion serialize
through a common owner lock on PostgreSQL, with SQLite writer serialization for
canonical local commands. A retry returns the saved response, timestamp and
snapshot IDs, without another acceptance or enrichment dispatch. Deleted or
superseded results return a safe conflict. The wizard retries the reviewed file,
mapping, digest and ID after an uncertain confirm instead of automatically
reparsing and creating a new command.

Holdings, active selection, immutable revision/holding payloads, original bytes,
both refresh snapshots and the response receipt share one transaction. Pre-commit
failures roll everything back. A lost acknowledgement after a successful commit
is recovered from the receipt. Refresh can carry expected_revision_id to reject
a competing stale update. Previously accepted revisions remain readable.

Original bytes use owner-scoped transactional database storage. Reads verify
size and SHA-256; legacy metadata without bytes is honestly unavailable.
Deleting a portfolio preserves shared sources until their final reference is
removed. Deleted receipts keep only retry tombstones; their private response
payload and portfolio/revision pointers are cleared. Another owner cannot read,
refresh or delete the source portfolio.

Legacy confirm keeps its response shape with additive portfolio/revision IDs,
bounded skipped details and queued enrichment counts. Simple upload and refresh
are adapters over the same command, not alternative parsers or persistence paths.
Legacy inline provider work is removed from the HTTP acceptance command.
UPLOAD_SCHEDULE_ENRICHMENT=false produces an honest not-started response and no
polling spinner. Best-effort background work is a separate boundary; durable
outbox/jobs, restartable enrichment and provider observations are W5/W6.

## Repeatable evidence

Run with the locked backend development environment:
- python scripts/check_workable_core.py --stage w4
- python scripts/check_w4_import.py
- backend pytest/Ruff plus frontend pinned type-check, lint, production build and upload contract tests

The W4 acceptance runner creates only a uniquely named disposable PostgreSQL
container and synthetic API processes. It verifies empty/prior-schema migration,
two owners, CSV/XLSX golden output and original bytes, cross-wrapper retries,
two-process concurrent create/refresh, expected-revision conflicts, source
deletion/re-import races, malformed ZIP/XML/CSV rejection, transaction faults,
lost commit acknowledgement, API restart, disabled-feature behavior and final
source deletion. All nine import/source/revision/snapshot/receipt tables are
compared around rejected operations. Its sanitized report is .local-reports/w4.json,
retained by exact-head CI along with the existing W1/W2 rehearsals.

Earlier scoped evidence remains in git history at commit 85a5dfe. Current
acceptance and exact-commit CI results are recorded on PR #54 and in M5.md.
The local W4 module gate passes; exact-commit CI and review/attachment evidence are maintained on PR #54. W5–W9,
human merge approval, browser acceptance and India-only hosted operation remain
separate work.

Local completion evidence: the complete W0–W4 gate passed all 1,620 backend tests (27 existing warnings), CI-scoped Ruff and all 18 disposable PostgreSQL acceptance checks, including 120 malformed-file requests. Pinned frontend type-check, production build, lint (three existing hook warnings) and seven upload/retry contract tests passed. Generated API contracts are current. Linux isolation/resource-denial checks passed in disposable network-disabled containers. All proof databases/processes were removed. No merge or release is implied.

CI acceptance distinguishes untracked tool environments from tracked source changes. It checks the tested Git tree against the requested PR head and rejects tracked source changes before/after the rehearsal. The GitHub merge checkout may have a different commit ID while its tested source tree is identical to the PR head.
