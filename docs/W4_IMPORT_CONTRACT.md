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
authentication token or idempotency key. V2 callers that omit it remain
temporarily compatible; the eventual canonical command must require it and
still needs a separate retry-stable idempotency key.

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
mappings return 422. This closes a silent-ignore path, but preview and confirm
still use different row-classification implementations; canonical parsing and
business-field rules remain W4 acceptance work.

## Fourth Slice: Shared CSV Removal

Neither confirm path now writes the fixed-name `portfolio_uploaded.csv` into a
shared uploads directory. The application has no reader for that file; accepted
holdings and revision metadata are already read from owner-scoped database
records. Upload tests fail if a shared dataframe CSV write is reintroduced.
This is not private source-byte storage: W3 records a digest and metadata, but
the original uploaded bytes are not durably retained. W4 still needs an
owner-scoped storage adapter before real-data use.

## Remaining W4 Gates

1. Define and enforce decimal, date, currency,
   asset-class, exchange/ticker resolution, lot aggregation and error-reporting rules. Add
   adversarial workbook fixtures and ingress resource limits.
2. Make preview and confirm share one canonical parser and row classifier;
   prove equivalent CSV/XLSX fixtures and bounded row-level diagnostics.
3. Require the preview digest and a separate retry-stable confirm command ID
   on the canonical path, with duplicate and conflict tests.
4. Store original source bytes behind an owner-scoped private storage adapter.
   The obsolete shared canonical CSV write is removed. No external
   storage service is provisioned by this document.
5. Keep legacy routes as thin compatibility wrappers around the canonical
   command, then prove restart, ownership, failure and concurrent retry paths.

W5 separately owns durable enrichment jobs, outbox delivery and worker
recovery. Neither W4 nor W5 is production-ready at this stage.
