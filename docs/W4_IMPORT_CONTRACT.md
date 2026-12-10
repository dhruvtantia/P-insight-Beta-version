# W4 Import Contract

W4 starts from merged W3 commit `a1d6d0dd9bbb7b430a8a498a2a415282e2f957e3`.
This is a staged contract, not a claim that the import module is complete.

## First Slice: Multipart Byte Boundary

`UPLOAD_MAX_FILE_BYTES` defaults to 10 MiB and must be positive. Parse,
legacy confirm, V2 confirm, portfolio refresh and the compatibility
`/portfolio/upload` route read at most one byte beyond that cap before
returning 413. The shared loader checks the cap again for direct callers.
All five routes use the same file-extension and dataframe loader. The
compatibility route now detects columns and normalizes holdings through the
same ingestion modules instead of writing an untrusted filename into the
shared uploads directory. A rejected oversized request does not create or
replace a portfolio. Only CSV and XLSX extensions are accepted; legacy XLS is
not part of this bounded import contract. The frontend picker uses the same
extension rule and 10 MiB file cap.

The ASGI multipart parser may spool a request before the endpoint reads it.
Deployment still needs a matching ingress/request-body limit to protect
temporary disk space.

Local verification covered the five HTTP routes' 413 response with no
portfolio/holding mutation, the direct loader's independent limit, an exact
limit success, and a bounded-read probe. The full backend suite and Ruff
passed. A disposable PostgreSQL API accepted a synthetic CSV through parse
and the compatibility route, created an owner-only accepted revision, returned
404 to the second synthetic identity, and left no shared raw file. A real
10 MiB-plus-one-byte HTTP upload returned 413 without creating another
portfolio or revision. The proof project and volume were removed.

## Second Slice: Table and Workbook Boundaries

Before dataframe parsing, the shared loader checks CSV rows, columns and
cells, and XLSX archive member count, total declared expanded bytes and
worksheet dimensions. Defaults are 10,000 data rows, 64 columns,
250,000 cells, 40 MiB declared expanded bytes and 256 archive
members. The resulting dataframe is checked again. Exceeding a limit returns
413. Unsupported or unreadable files return 422. These are resource ceilings,
not validation of business fields or a guarantee of safe request-body
handling before FastAPI creates an UploadFile.

Only one worksheet is accepted. A multi-sheet workbook returns 422 rather than
silently importing its first sheet and discarding the rest. A sheet-selection
workflow can be added later without changing existing imports.

CSV input is UTF-8, with an optional UTF-8 BOM. Invalid UTF-8 returns 422.
Other encodings are not silently guessed.

CSV and XLSX column names must be nonempty, unique text after trimming.
CSV rows must have the same number of cells as their header; otherwise pandas
could infer an index or shift financial values into different columns. These
structural errors return 422 before any upload route writes a portfolio.
Quoted commas, multiline quoted fields and blank physical lines remain valid.
Blank lines still count against the preflight row cap. The preflight still
checks row, column and cell ceilings before returning a structural error, so
an oversized malformed file does not evade the resource limits. Malformed
worksheet XML, including errors raised during lazy header reading, returns a
sanitized file-read error.

## Identifier Policy Slice

ISIN-like identifiers are accepted as holdings and marked with a warning in
preview and V2 confirm. Legacy confirm also accepts them and includes a warning
count in its message. Exchange-symbol price and fundamentals lookup may be
unavailable; the app must not fabricate those observations. This makes the
three paths agree on acceptance, but full exchange/ticker resolution remains
an open W4 business-data rule.

## Preview-to-Confirm Digest Slice

Preview returns SHA-256 of the original bounded upload bytes. The upload wizard
sends that digest with V2 confirm, which rejects malformed digests with 422 and
changed bytes with 409 before persistence. This prevents a file substitution
between the user's review and confirmation. The digest is evidence, not an
authentication token or idempotency key. Authenticated V2 callers must send
both the digest and the separate import command ID returned by preview;
unauthenticated local compatibility mode still permits omission.

## Retry-Stable V2 Confirm Slice

Preview issues a fresh random import command ID. The upload wizard carries it
through V2 confirm. An authenticated request missing either this ID or the
preview digest returns 422 before persistence. A retry with the same owner,
command ID, original bytes and normalized holdings returns the existing
portfolio and active revision without creating another portfolio, snapshot or
background enrichment task. Reusing that ID with changed bytes or holdings,
or after its portfolio has been superseded, returns 409. Separate owners may
use the same ID independently. IDs are bounded to 128 ASCII characters and
validated before database writes.

The owner row lock and revision uniqueness constraint serialize simultaneous
requests on PostgreSQL. A synthetic-only disposable PostgreSQL proof ran two
concurrent confirms and observed one portfolio, one revision and one holding;
the proof volume was removed. This is a V2 confirm guarantee, not yet a
guarantee for legacy confirm, refresh, the compatibility upload route, or
durable background work. Original-byte persistence was added in the later
Original Source Storage Slice below.

## Finite Number Slice

The shared numeric cleaner now rejects non-finite values, including overflowed
scientific notation such as `1e309` and native infinity values. A required
quantity or average cost containing one of these values is a row error in
preview and cannot be confirmed as a holding. A V2 confirm containing only
such a row returns 422 without creating a portfolio. This closes a path where
infinity could enter holdings and break valuation or JSON responses.

A mapped current-price cell that is nonempty but unparsable, non-finite or
negative is also a row error in preview and both confirm classifiers. Blank,
`-`, `N/A`, `NA`, `none` and `nan` remain explicit missing-price placeholders.
An invalid single-row V2 confirm returns 422 without creating a portfolio.

Later Numeric Syntax, Purchase Date and Explicit Currency Declaration slices
below extend these checks. Magnitude limits, decimal precision and complete
currency/format policy remain required before W4 acceptance.

## Shared Row Classifier Slice

Preview, legacy confirm and V2 confirm now call one ingestion row classifier.
It produces the same canonical holding values, structured error reasons and
warnings for all three consumers. Preview exposes `_errors` and `_warnings`
alongside its existing summary fields; the UI shows the actual reasons for
previewed rows instead of assuming every warning is an ISIN warning. V2 keeps
its existing response schema through a thin adapter, and model-construction
exceptions remain sanitized to the public invalid-row reason.

The preview is still limited to the first six rows. V2 already caps rejected
and warning detail lists at 20 each while reporting the complete row counts;
the UI now shows those totals, labels its first five displayed details and
shows all warnings on each displayed row. Numeric parse failures no longer log
or echo raw cell contents, rejected-row ticker labels are capped at 64
characters, and very large finite numbers use short scientific notation in
warnings. Canonical preview text fields and other public response surfaces
still need explicit length limits. W4 also needs complete financial-field
grammar and adversarial CSV/XLSX parity fixtures.

When a user changes the detected column mapping, the wizard reparses the same
file with that mapping before showing the final sample and issuing a fresh
import command ID. The selected mapping is validated with the same field and
source-column rules as confirm. Full-file valid, warning and invalid counts
come from the shared row classifier; the wizard does not claim that rejected
rows will import. A regression test compares those counts to the V2 result.
Only the first six rows are displayed, but preview also returns the first 20
rejected-row and warning-row diagnostics for the full file. The wizard shows
the first five of each with the complete counts; a test covers errors after
the visible sample and the response cap.

## Duplicate Position Slice

All five upload paths reject repeated normalized ticker symbols among valid
positions with 422 before writing holdings. For example, `NSE:TCS` and `tcs`
are the same ticker; a separately rejected invalid row does not count.
Preview checks duplicates when required columns can be detected; confirm and
refresh check the user's final mapping. Duplicate rows are not silently
combined because weighted cost basis, lots, dates and conflicting prices need
an explicit aggregation contract. Users must combine those positions in their
source file for now.

The XLSX sheet-dimension preflight relies on workbook metadata and the
archive's declared expanded sizes. The final dataframe shape check provides
another guard, but malformed archive and XML edge cases still require
adversarial testing and deployment-level body/time/memory limits.

## Third Slice: Mapping Integrity

Legacy confirm, V2 confirm and portfolio refresh now check the supplied
canonical-to-file mapping against the parsed table before writing anything.
Required fields must be mapped, source columns must exist, canonical field
names must be known, and a source column cannot be assigned twice. Invalid
mappings return 422. Preview now validates an explicit mapping as well, and
preview and confirm use the shared classifier. Remaining business-field rules
still require W4 acceptance work.

## Fourth Slice: Shared CSV Removal

Neither confirm path now writes the fixed-name `portfolio_uploaded.csv` into a
shared uploads directory. The application has no reader for that file; accepted
holdings and revision metadata are already read from owner-scoped database
records. Upload tests fail if a shared dataframe CSV write is reintroduced.
At that slice, W3 recorded only a digest and metadata. The later Original
Source Storage Slice below now retains the exact bytes through an owner-scoped
transactional database adapter; hosted operational gates remain open.

## Remaining W4 Gates (current backlog)

Six substantive work areas remain after the scoped slices below. These are
work areas, not a promise of six commits or a completion percentage; each may
need multiple implementation/test loops and review corrections.

| Area | Remaining acceptance work |
| --- | --- |
| Financial grammar | Decimal precision/rounding, magnitude limits and remaining currency/unit policy. Calendar grammar is implemented; business date cutoffs/timestamp policy still need explicit scope. Duplicate positions remain explicitly rejected, never silently aggregated. |
| Asset/instrument policy | Declared Equity/ETF handling is implemented below. Remaining declaration vocabularies, exchange/ticker/ISIN grammar and instrument eligibility need acceptance; provider resolution remains W6 work. |
| Workbook/style policy | Row/column defaults, conditional styles and arbitrary format handling beyond direct-cell checks. Formula cells now follow the values-only policy below. |
| Hostile files and ingress | Archive identity/integrity preflight is implemented below. Further adversarial ZIP/XML/CSV fixtures, coordinate/resource ceilings, multipart/body/time/memory limits before expensive parsing remain open. |
| Canonical retry parity | Extend the V2 digest/retry command to legacy confirm, compatibility upload and refresh through thin wrappers, preserving atomic revisions and safe conflicts. |
| Diagnostics and final proof | Remaining API/error response bounds; consolidated failure, restart, ownership and concurrent-retry acceptance rehearsal, exact-commit CI and review evidence. |

Original bytes now use owner-scoped transactional database storage. Hosted
capacity, encryption, backup/restore, retention/export and India-only operational
evidence remain prerequisites for real-data use; no hosted service is selected
or provisioned here. W5 durable jobs/outbox/worker recovery and W6-W9 remain
separate unaccepted stages. Keep PR #54 draft until W4 acceptance and review pass.

## Original Source Storage Slice (2026-12-09)

Authenticated upload acceptance now stores the exact bounded original bytes
(including BOM and line endings) through `DatabaseSourceStorage`. The opaque
`SourceObject.storage_key` addresses an owner-scoped database blob; filenames
are metadata and never filesystem paths. The adapter uses the caller's SQL
transaction, so source bytes, metadata, accepted revision and holdings commit
or roll back together. This local implementation uses existing PostgreSQL
storage rather than provisioning an external object service. The 10 MiB
configured upload cap also applies to direct adapter writes.

Revision-scoped reads require owner, portfolio and revision, then check stored
size and SHA-256 before returning bytes. Opaque keys alone grant no access.
There is no public file URL or new HTTP download route. Repeated source bytes
are reused within an owner, never across owners. Deleting a portfolio keeps
sources referenced by another portfolio and removes the last reference's bytes
in the same transaction. Failed deletion rolls both metadata and bytes back.

Migration `b7d9e3a1f602` creates private blob storage without inventing bytes for
older metadata or legacy database snapshots. Such records remain explicitly
unavailable; accepting the same source in a new command can populate missing
bytes. Downgrade discards stored blobs and clears their database storage keys;
backup/restore is required before any operational downgrade involving real data.

Verification: two initial storage tests failed before implementation. Afterward
842 backend tests passed, Ruff passed, and the updated refresh/ownership storage
checks passed (59 focused tests). A new disposable PostgreSQL database migrated
from empty, accepted a synthetic CSV through HTTP preview and V2 confirm, returned
the same portfolio on retry with one stored source, denied the second identity,
and retained byte-identical original content after PostgreSQL restart. Removing
the final reference removed its blob. No provider or hosted storage was required.

This closes the local original-byte persistence slice, not all W4 gates. The
existing database is now also a source-file storage processor: capacity,
encryption, access controls, backup/restore, retention/export and India-only
operation must be reviewed before hosted or real-data use. W5 durable jobs,
legacy command parity, full financial grammar and ingress/adversarial-file
limits remain open. No deployment or residency guarantee follows from this adapter.

## Numeric Syntax Slice (2026-12-09)

The shared row classifier now uses the pure `ingestion.numeric` parser instead
of stripping arbitrary currency symbols and trailing words. Previously `$100`,
`100 USD`, `100 shares` and malformed separators could silently become valid
INR values. Such nonempty cells are now row errors in preview, both confirm
classifiers, refresh and the compatibility upload route.

Accepted numeric syntax:

- ASCII digits, optional leading sign, decimal point and scientific exponent;
  surrounding whitespace is trimmed. Examples: `1000.25`, `.25`, `1.`, `+1.25e3`.
- Ungrouped integers or correctly grouped Western/Indian thousands, for example
  `1,234,567.25` and `1,23,456.78`. Internal whitespace, underscores, malformed
  grouping, Unicode digits and trailing unit/currency text are rejected.
- Price fields may have one case-insensitive `INR`, `Rs`, `Rs.` or `₹` prefix.
  Quantity may not carry a currency prefix. Foreign symbols are rejected;
  this parser performs no currency conversion.
- Numeric text is bounded to 128 characters after outer trimming, including any
  prefix. Non-finite/overflowed values and nonzero decimals that would underflow
  to floating-point zero are rejected. Boolean values are not quantities.
- Existing sign rules remain: quantity and average cost must be positive;
  current price may be zero but not negative. Existing explicit missing-price
  placeholders remain allowed. Errors do not echo the numeric source text.

The representation remains the existing floating-point holding schema. This
slice does not establish financial magnitude limits, decimal scale/rounding,
validation of separate currency columns or XLSX number-format metadata,
asset-class/date policy, or instrument resolution. Those remain explicit W4
acceptance gates; numeric text syntax alone cannot certify a file's currency.

Red/green evidence: 73 new cases failed on the preceding implementation, with
20 compatibility cases already passing. After implementation, 153 focused
numeric/ownership tests passed, then all 944 backend tests passed (27 warnings),
Ruff and diff checks passed. The authenticated route checks prove invalid
numeric input cannot replace holdings, advance a revision or add source blobs;
the portfolio remains readable afterward. A disposable empty PostgreSQL
rehearsal imported CSV and XLSX with explicit INR prices, confirmed preview and
stored values, rejected a `$100` refresh without changing revision/source,
served correct portfolio values and denied another owner. Its container and
synthetic database were removed. Exact-commit GitHub CI is recorded on draft
PR #54; this remains a staged W4 candidate.

## Purchase Date Slice (2026-12-09)

A nonempty mapped purchase date must now be a valid, unambiguous Gregorian
calendar date. The previous fallback stored arbitrary text and guessed the
first matching interpretation of ambiguous day/month values. Preview, both
confirm classifiers, refresh and compatibility upload now share a pure,
locale-independent parser and normalize accepted dates to `YYYY-MM-DD`.

Supported inputs:

- Exact `YYYY-MM-DD` or eight-digit `YYYYMMDD`.
- `D/M/YYYY` or `D-M-YYYY` (one or two digits per component) only when the
  day-first and month-first interpretations yield exactly one distinct valid
  date. `15/04/2024` and `04/15/2024` both resolve to `2024-04-15`;
  `04/04/2024` is unambiguous, while `03/04/2024` is rejected. No locale is guessed.
- English month names/three-letter abbreviations: `15 Apr 2024`,
  `15-April-2024`, `April 15, 2024` (case-insensitive).
- Real XLSX date cells and timezone-free midnight datetimes, including pandas'
  `YYYY-MM-DD 00:00:00` representation. ISO midnight with `T` is also accepted;
  an optional fractional second must contain only zeros (up to six digits).
  Nonzero time or timezone information is rejected rather than discarded.
- Empty values and the existing `-`, `N/A`, `NA`, `none`, `nan` placeholders
  remain missing optional dates. Unformatted Excel serial numbers, two-digit
  years, malformed/ambiguous dates and dates longer than 64 trimmed characters
  are row errors. Leap years and impossible dates are checked.

The bounded public error asks for `YYYY-MM-DD` without echoing the source cell.
Invalid source date text is not returned as canonical preview data or logged.
Previously accepted revisions are unchanged. Future-date/business cutoffs and
broker timestamp/timezone interpretation require separate contracts; this is
calendar validation, not trade-date verification.

Red/green evidence: 38 new cases failed before the fix and 12 compatibility
cases passed. Afterward, 50 date tests and 113 focused date/ownership tests
passed. Authenticated rejection checks cover all four mutation routes and
prove portfolios, holdings, active revisions and original source blobs remain
unchanged; portfolio reads continue to work. A disposable empty PostgreSQL
rehearsal accepted an ISO CSV date and native XLSX date, showed the same ISO
value in preview and portfolio reads, rejected an ambiguous-date refresh without
changing the revision/source, and denied another owner. Its synthetic database
and container were removed. The final full suite passed 1,002 backend tests
(27 warnings); Ruff and diff checks passed. Exact-commit CI evidence is recorded
on draft PR #54. Remaining W4 financial, ingress/adversarial-file and command
parity gates remain open.

## Explicit Currency Declaration Slice (2026-12-09)

The shared row classifier now checks recognized declaration columns independently
of the selected field mapping. Omitting a declaration column from a custom
mapping cannot bypass validation. Column names are case-insensitive, with
spaces, hyphens and underscores normalized. Recognized names are `currency`,
`currency_code`, `price_currency`, `cost_currency`, `average_cost_currency`,
`quote_currency`, `base_currency`, `trading_currency` and `settlement_currency`.
Every nonblank declaration in a row must be `INR`, `₹`, `Rs` or `Rs.` (ignoring
case and surrounding whitespace). Blank/absent declarations retain the existing
INR-only import assumption; other values, including unknown codes, are row errors.
Contradictory columns fail closed. Declaration columns are excluded from fuzzy
financial-field detection, so `Price Currency` cannot become `current_price`.

Mapped average-cost/current-price headers retain their original labels for
validation. Parenthesized/bracketed three-letter currency-like tags, `Rs`/`Rs.`
and `₹` are checked, including `/share`, `/unit`, `per share` and `per unit`
forms (singular/plural). All annotations are checked, so adding `(INR)` after
`(USD)` does not hide the foreign declaration. Nested, mismatched or unfinished
parentheses/brackets on mapped price headers are rejected rather than letting
an inner valid label hide an outer foreign label. NSE/BSE exchange labels remain
allowed; other three-letter unit tags require a supported INR label. Non-INR
Unicode currency symbols anywhere in a mapped price header are rejected.
Ordinary non-currency annotations remain metadata. No conversion is performed,
and the bounded error does not echo the declaration's cell value.

`UPLOAD_MAX_HEADER_CHARACTERS` defaults to 256 positive characters per trimmed
column name. CSV/XLSX preflight checks this before dataframe parsing, preventing
per-row currency validation from repeatedly processing an oversized header.
Exceeding the cap returns 413 on all five upload routes without persistence;
the exact configured boundary is accepted. This is one header-text/resource
limit, not completion of response-text or ingress limits.

This slice validates the declared vocabulary above, not arbitrary prose,
unrecognized currency-column names or XLSX number-format/style metadata. In
particular, a styled Excel numeric cell can still carry currency information
outside the textual cells/headers covered here. That remains an explicit W4
gate, alongside decimal precision/magnitude, asset class, instrument resolution,
adversarial archives/ingress and legacy command parity. Do not interpret an
accepted synthetic fixture as certification of a real file's currency.

Evidence: 44 new cases failed before the fix, with 15 compatibility cases already
passing. Expanded checks cover unmapped/custom-mapped declarations, multiple
currency columns, both price fields, conflicting header annotations, valid INR
CSV/XLSX parity and honest partial-import counts. Self-review then added eight
red cases proving nested/malformed annotations could hide currency metadata;
those now fail closed. The final 213 focused currency/ownership tests passed,
then the full backend suite passed 1,152 tests (27 warnings),
including five HTTP header-cap checks. Ruff/diff checks passed. A disposable empty
PostgreSQL rehearsal accepted INR-declared CSV/XLSX data, preserved revision and
exact source bytes after a USD-declared refresh was rejected, returned correct
portfolio values and denied another owner. Its container/database was removed.
Exact-commit CI evidence is recorded on draft PR #54. W4 remains incomplete.

## Direct XLSX Cell Format Slice (2026-12-09)

XLSX preflight now checks the direct number-format code of every nonempty data
cell in the bounded acceptance grid before dataframe parsing. A numeric `100`
with a USD cell format is no longer silently accepted as an INR price. The
check applies to the table independently of custom mappings, so selecting a
different price column cannot hide an unsupported used format elsewhere.
Unused style definitions and truly blank cells are not treated as numeric data.

The pure format validator accepts a closed set defined in
`backend/app/ingestion/excel_formats.py`:

- General and text formats; common built-in non-currency numeric, scientific,
  fraction and non-currency accounting formats; plain/grouped number patterns
  with up to ten display decimal zeros and supported scientific exponents.
- Simple rupee/quoted INR/quoted Rs prefixes and explicit INR locale-format
  tokens such as `[$₹-en-IN]#,##0.00`. Locale tokens are not used to infer or
  convert currency or to make residency claims.
- Common built-in date/time formats and explicit ISO/Indian/English date display
  formats. A native Excel date displayed as `dd/mm/yyyy` still normalizes to the
  same ISO calendar date; the existing calendar/time validation is unchanged.

Codes are bounded to 128 characters. Unapproved literal/conditional/complex
custom formats, foreign currency, percentages and scaling formats are rejected
with 422 and a bounded cell coordinate, without echoing the format string or
cell value. Unknown formats should be changed to a supported format (such as
General); the server does not render formats, evaluate formulas or convert
financial units. Preflight inspects formula-cell formatting even when a cached
result is missing; the existing dataframe reader still reads cached values.
Full formula/cached-result acceptance policy remains open.

Read-only worksheet dimensions are checked, then reset before a bounded scan of
actual cells. This prevents understated dimensions from hiding accepted cells'
formats or duplicate/blank headers. Observed row/cell/column limits are checked;
populated columns require headers. The final dataframe shape check remains
independent. This is not complete hostile-XML/ZIP/ingress resource protection.

This slice covers direct cell formats. Row/column default styles, conditional
formatting, arbitrary number-format languages and the complete workbook/formula
policy remain unaccepted W4 gates. Textual currency-declaration vocabulary,
precision/magnitude, asset class/instrument resolution, response bounds and
legacy command parity also remain open. Previously accepted data is unchanged.

Evidence: 17 initial cases were red before the fix; 12 compatibility cases
already passed. Four additional cases protected common date-display formats.
The malformed-dimension fixtures assert their XML was actually changed. A
comparison against baseline `b084a03` proved the same USD-formatted bytes behind
understated dimensions previously reached dataframe parsing and now fail at C2.
Final focused format/ownership/input-bound checks passed 155 tests; the complete
backend suite passed 1,194 tests (27 warnings), Ruff and diff checks passed.
All five upload routes reject unsupported formats without creating holdings;
authenticated checks also preserve prior holdings, revision and source bytes
across all four mutation paths. A disposable PostgreSQL rehearsal accepted
numeric INR-styled XLSX cells and localized date display alongside CSV, returned
matching preview/portfolio values, rejected a USD-styled refresh without changing
the revision/source, and denied another owner. The container/database was
removed. Exact-commit CI is recorded on draft PR #54; W4 remains incomplete.

References: [Excel formats change display, not the stored number](https://support.microsoft.com/en-us/excel/display-dates-times-currency-fractions-or-percentages),
[openpyxl read-only dimensions](https://openpyxl.readthedocs.io/en/stable/optimized.html),
[openpyxl styles](https://openpyxl.readthedocs.io/en/stable/styles.html).

## Mapped Holding Text Slice (2026-12-09)

The shared import classifier now validates trimmed/normalized holding text
before constructing a holding. Limits are ticker 20, name 150, sector 100,
industry 150 and notes 2,000 Unicode characters. The first four match existing
PostgreSQL holding columns; notes has an application bound over the existing
Text column. These are import rules, not a migration or a change to editing,
provider, broker or other module contracts.

An over-limit value is a row error, not silently truncated accepted data.
Its canonical preview field is null and its bounded error names the field/limit
without echoing the value. Exact-limit values are preserved, including notes.
Legacy skipped-row ticker labels now use the same bounded 64-character raw
label as V2. Accepted values are unaffected; prior revisions are not rewritten.

Mapped native text containing NUL is also a row error with a null canonical
field. CSV preflight rejects NUL anywhere in the table before pandas can remove
it and change an identifier/value. Existing row/column/cell resource-limit
priority is retained. XLSX XML parsing already rejects illegal XML characters.
Other notes whitespace, including normal newlines, keeps existing behavior.

Evidence: 12 new cases were red before implementation, with five compatibility
cases already passing. 109 focused text/diagnostic/ownership tests passed;
the full-suite evidence is recorded on draft PR #54. Tests cover CSV/XLSX exact
limits and overflows, all five HTTP NUL boundaries, bounded legacy diagnostics,
and authenticated rejection preserving holdings/revisions/source blobs across
all four mutation routes. A disposable PostgreSQL rehearsal accepted both
CSV/XLSX at every exact boundary, checked stored lengths without truncation,
rejected an oversized-ticker refresh while preserving revision/original bytes,
returned correct portfolio reads and denied another owner. Its container and
synthetic database were removed. Ruff/diff checks and exact-commit CI are
recorded on the draft PR.

This closes mapped holding text bounds only. Filename/portfolio-name metadata,
other response surfaces, financial precision/magnitude, instrument/asset-class
policy, remaining workbook/ingress controls and legacy retry parity remain W4
gates. No real-data or deployment acceptance is implied.

## Upload Metadata Slice (2026-12-09)

The shared filename boundary now permits up to 255 original Unicode characters
and rejects empty/oversized filenames, path separators, ASCII controls and DEL
with a bounded 422 error before parsing/persistence. This is upload metadata;
filenames are never used as storage paths. Direct upload/refresh persistence
also validates metadata before mutating existing data.

The full accepted filename is preserved in portfolio/source metadata and upload
responses. Generated portfolio names fit the existing 100-character column;
auto-upload and pre/post-refresh snapshot labels fit 200 characters. Only the
display portion of a generated label is shortened, with a visible ellipsis;
original filenames, source bytes and financial values are not truncated. Short
labels retain their previous text. An explicit upload name must be valid,
nonblank and at most 100 trimmed characters before any portfolio deactivation.
Generic create/rename and provider/broker naming policies are unchanged.

Seven initial regression tests were red before implementation. All 102 focused
metadata/ownership tests passed, then all 1,245 backend tests passed (27 warnings).
Ruff/diff checks passed. Tests cover every HTTP upload route, invalid metadata
preserving existing owner data, and 255-character filename upload/refresh and
snapshot labels across all three upload commands. A disposable empty PostgreSQL
rehearsal accepted maximum-length CSV/XLSX filenames, preserved their full source
metadata and original bytes, created bounded portfolio/snapshot labels through
successful refresh, rejected a 256-character filename without changing the
revision/source, and denied another owner. Its container/database was removed.
Exact-commit CI evidence is recorded on draft PR #54. W4 remains incomplete.

## Values-Only XLSX Formula Policy (2026-12-09)

XLSX uploads now require values-only cells. Typed Excel formulas in headers or
data—including unmapped columns, shared/array formulas and formulas with stale
or missing cached results—return 422 before dataframe parsing. The bounded error
identifies the cell and asks the user to replace formulas with values. The server
never evaluates or recalculates formulas and does not echo their contents.
This policy applies to preview and every confirm/refresh/compatibility route.

Literal text cells beginning with `=` remain literal text. CSV strings are also
text, subject to the existing field grammar; this is not approval of future CSV
export behavior or a general spreadsheet-execution feature. Existing accepted
revisions are not rewritten, and older source objects are not recalculated.

The actual worksheet scan now streams physical rows/columns and stops on the
first observed resource-limit breach, instead of clipping iteration to a fixed
rectangle that could hide sparse uncached formulas. Resource ceilings still take
priority over formula diagnostics. Misleading dimensions cannot hide the tested
sparse row/column cases. This remains a library-backed parser, not proof of all
hostile XML/ZIP/coordinate encodings or deployment ingress/time/memory limits.

Evidence: 19 initial formula cases were red before implementation, with one
literal-text compatibility case passing. An additional sparse-column regression
exposed the old clipped scan and now returns 413 before dataframe parsing.
Final focused formula/ownership checks passed 116 tests; the complete backend
suite passed 1,271 tests (27 warnings), Ruff and diff checks passed. A comparison
against baseline `aaa8d4c` proved the same formula bytes previously yielded
cached average cost 999 and now fail at C2. A disposable PostgreSQL rehearsal
accepted values-only CSV/XLSX through upload and refresh, rejected a cached-formula
refresh without changing revision/original source bytes, retained correct
portfolio reads and denied another owner. Its container/database was removed.
Exact-commit CI evidence is recorded on draft PR #54.

This completes the formula-cell acceptance policy slice. Row/column default
styles, conditional formats, arbitrary style metadata, hostile-file/ingress
controls, financial rules, retry parity and final W4 acceptance remain open.

## Numeric Conversion Preservation Slice (2026-12-09)

The shared numeric parser now rejects a declared decimal when conversion would
change its value in the current canonical floating-point representation. It
compares the parsed Decimal to the canonical float's decimal round-trip string.
For integral inputs, it also requires the binary float to represent the exact
integer, so a short float representation cannot hide changed integer units.
These checks apply to quantity, average cost and current price through the
shared classifier, including direct numeric callers and CSV/XLSX text cells.

For example, `9007199254740993`, `1000000000000000100` and
`100.000000000000001` are rejected instead of silently changing. `0.1`, `0.125`,
`1234.56`, representable integers and redundant trailing zeros retain their
value. Some extreme but finite values that passed the previous finite-number
guard (including `1e300`) now fail precision checks. A representable large value
(`1e20`) still exercises the bounded warning path. Invalid numeric preview
fields are null, and diagnostics do not echo their source value.

This is a conversion guard, not a Decimal schema migration, exact decimal
arithmetic or completion of the financial grammar. Binary fractions such as
0.1 remain floating-point values, and aggregate calculation/rounding policy is
not established here. Native XLSX numbers have already been interpreted by the
workbook/dataframe reader; raw XLSX numeric-lexeme fidelity is not established by
these text/native-parser checks. Explicit scale, magnitude and transport/storage
precision rules remain W4 gates. Users must make any deliberate rounding in the
source and review the resulting preview; the import does not silently round it.
Previously accepted revisions are unchanged.

Evidence: 38 initial cases were red before implementation, with seven compatible
cases passing. Expanded tests cover integer representation beyond the initial
examples. Final focused precision/ownership/diagnostic checks passed 161 tests;
the full backend suite passed 1,335 tests (27 warnings), Ruff/diff checks passed.
A baseline comparison against `b2b3dd7` confirmed changed integer units and a
rounded average cost; the candidate rejects both. Authenticated rejection checks
preserve holdings, revisions and source blobs across all four mutation routes.
A disposable PostgreSQL rehearsal accepted precision-preserving CSV/XLSX values
through upload/refresh, retained quantity 0.125 and the expected price, rejected
a lossy decimal refresh without changing revision/source bytes, and denied
another owner. Its container/database was removed. Exact-commit CI is recorded
on draft PR #54; W4 remains incomplete.

## Mapping Command and Error Bounds (2026-12-09)

Explicit `column_mapping` JSON is now limited to 32 KiB of UTF-8 before decoding.
The exact byte boundary is accepted; overflow returns 413. A character-count
check avoids encoding an already oversized string, and UTF-8 length then catches
multibyte overflow. The limit accommodates every current canonical field mapped
to a distinct 256-character astral-Unicode header, even with JSON ASCII escaping.
This is a service-level command bound, not a multipart/ingress memory guarantee.

JSON object keys must be unique after escape decoding. Repeated canonical fields
are rejected with 422 even when values are identical; `quantity` and its escaped
spelling cannot silently overwrite each other. A strict typed mapping is validated
only after this check. Malformed, overly deep and wrong-type JSON return bounded
422 errors without exposing the raw command. Normal mapping JSON retains its
existing API shape and semantics.

Unknown-field errors report a count, not untrusted key text. Missing-source-column
errors identify the affected known canonical fields, not client-supplied labels.
Required-field and duplicate-source errors remain bounded. These mapping errors
stay below 256 characters in the tested worst cases. Source values, submitted
mappings and original bytes are not silently truncated.

This boundary applies to the four explicit-mapping routes: preview, both confirms
and refresh. Compatibility `/portfolio/upload` still auto-detects columns and
does not consume a mapping command; its canonical-wrapper parity remains open.

Evidence: seven initial cases were red, with five compatibility cases passing.
All 150 focused mapping/ownership/contract checks passed, then all 1,365 backend
tests passed (27 warnings), Ruff/diff checks passed. Tests cover escaped duplicate
keys, exact/multibyte byte limits, maximum valid Unicode labels, deep JSON,
bounded private-label errors, every mapping HTTP route and authenticated invalid
commands preserving prior portfolios/revisions/source bytes. A disposable empty
PostgreSQL rehearsal accepted valid CSV/XLSX mapping upload/refresh, rejected
duplicate/oversized/private-label commands without changing revision/source,
served correct portfolio values and denied another owner. Its container/database
was removed. Exact-commit CI is recorded on draft PR #54; W4 remains incomplete.

## Declared Asset-Class Slice (2026-12-09)

Imports now preserve an explicit supported asset class instead of always writing
Equity or treating an Asset Class column as sector data. Accepted classes are
Equity and ETF. Case/space/hyphen variants are normalized: equity/equities and
stock/stocks become Equity; ETF and exchange-traded fund become ETF. Blank or
absent declarations retain the existing Equity assumption. This assumption is
visible in the preview; it is not instrument verification.

Recognized headers are asset_class, asset_type, security_type and instrument_type
with case-insensitive whitespace/hyphen/underscore/period/slash normalization. Parenthetical
or bracketed decorations after those base labels do not hide declarations.
These columns are reserved from fuzzy ticker/name/sector detection. All recognized
source declarations and any explicitly mapped custom class column must resolve
to the same supported class. Omitting a mapping does not hide Bond/Crypto/unknown
classes; conflicting declarations are row errors. Invalid canonical class values
are null and bounded errors do not echo the raw value. No class is inferred from
a ticker, sector, fund category or broker execution product.

The optional canonical asset_class mapping is supported across preview and all
confirm/refresh/compatibility classifiers. Its default is excluded from the
missing-provider-enrichment list: the UI must not imply that market data will
supply a missing class. The mapping control and preview table now display asset
class. Accepted holdings/revisions and owner-scoped reads retain ETF consistently.
Older accepted revisions are not rewritten; provider enrichment/resolution and
broader instrument eligibility remain separate unaccepted work.

Evidence: 26 initial cases were red. Self-review added two red cases for decorated
headers, then two red separator cases to align detection and validation. All
now reserve/validate declarations even when mapping is omitted. Final focused
class/ownership checks passed 147 tests; all 1,404 backend tests passed (27
warnings), Ruff/diff checks passed. Frontend checks used verified temporary Node
24.19.0/pnpm 11.15.1, frozen dependencies: type-check, production build and lint
passed (three existing hook warnings). Three production-component static-render
regressions prove Equity/ETF preview text and class mapping/default guidance;
they now run in CI. This is not a browser journey or W8 acceptance.

A disposable empty PostgreSQL rehearsal accepted ETF-declared CSV/XLSX through
upload/refresh, matched class in preview/revision/holding/portfolio reads, rejected
unsupported Bond input without changing revision/source bytes, and denied another
owner. Its container/database was removed. Exact-commit CI is recorded on draft
PR #54. Unknown declaration vocabularies, actual instrument/exchange verification,
remaining financial rules, workbook/ingress controls and retry/failure proof
remain W4 gates; no deployment or real-data approval is implied.

## Workbook Archive Identity and Integrity Slice

XLSX archive preflight now runs before any workbook XML or dataframe parser.
Member-count and declared expanded-byte limits retain priority and return 413.
The supported archive profile permits stored and DEFLATE members with unique
exact names and canonical relative forward-slash paths. Duplicate names,
absolute/drive/backslash paths, empty/dot/parent path components, control/NUL
names, encrypted entries, unsupported compression and nonempty directory entries
return the same bounded 422 file-read error without exposing member names.
This validates the uploaded package; it does not extract members to disk.

Every member is streamed to EOF in chunks of at most 64 KiB, including parts
ignored by the workbook reader. The pass checks observed expanded bytes against
the shared budget, verifies member size and lets the ZIP reader check CRC and
local/central-header agreement. Corrupt ignored parts no longer pass simply
because openpyxl never reads them. Intact ignored parts and empty directory
entries remain supported. CRC is an integrity check, not source authentication.

The tests cover all five HTTP upload paths and check rejection before either
parser. Authenticated mutation checks compare all columns across portfolios,
holdings, accepted revisions/holdings, source metadata/bytes and snapshots/
holdings; archive rejection must leave all eight tables unchanged. Existing
retry and ownership rejection checks now use this stronger state comparison.

A disposable empty PostgreSQL rehearsal accepted a synthetic XLSX through
preview, confirm and refresh, then rejected 13 invalid archive variants across
all five routes (65 requests) without changing any of those tables or original
source bytes. Owner reads retained the accepted values; another owner received
404. The proof container/database was removed. This closes the scoped archive
identity/integrity gap, not the remaining hostile-file/ingress gate: XML parser
complexity, worksheet coordinates, broader adversarial fixtures and process/
ingress time/memory ceilings still need acceptance.

Verification: 25 initial regression cases were red; final focused archive/
ownership checks passed 162 tests. The final full backend suite passed all
1,451 tests (27 existing warnings), including the stronger eight-table state
comparison. Ruff and diff checks passed. With the verified temporary Node
24.19.0/pnpm 11.15.1 toolchain, frontend type-check, lint, all three upload UI
render tests and the production build passed (three existing hook warnings).
Exact-commit CI evidence is recorded on draft PR #54.
