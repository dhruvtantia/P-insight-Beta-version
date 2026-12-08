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
replace a portfolio. CSV, XLSX and legacy XLS extensions remain accepted by
the existing loader; this slice does not certify their full data contract.

The ASGI multipart parser may spool a request before the endpoint reads it.
Deployment still needs a matching ingress/request-body limit to protect
temporary disk space. The byte cap does not bound expanded XLSX content,
workbook sheets, rows, columns or cells.

Local verification covered the five HTTP routes' 413 response with no
portfolio/holding mutation, the direct loader's independent limit, an exact
limit success, and a bounded-read probe. The full backend suite and Ruff
passed. A disposable PostgreSQL API accepted a synthetic CSV through parse
and the compatibility route, created an owner-only accepted revision, returned
404 to the second synthetic identity, and left no shared raw file. A real
10 MiB-plus-one-byte HTTP upload returned 413 without creating another
portfolio or revision. The proof project and volume were removed.

## Remaining W4 Gates

1. Define and enforce CSV/XLSX encoding, workbook, row, cell, decimal, date,
   currency, asset-class, ticker/ISIN, duplicate and error-reporting rules.
2. Make preview and confirm share one canonical parser and mapping validator;
   prove equivalent CSV/XLSX fixtures and bounded row-level diagnostics.
3. Require a retry-stable confirm command ID with duplicate and conflict tests.
4. Store original source bytes behind an owner-scoped private storage adapter
   and remove the shared canonical CSV compatibility write. No external
   storage service is provisioned by this document.
5. Keep legacy routes as thin compatibility wrappers around the canonical
   command, then prove restart, ownership, failure and concurrent retry paths.

W5 separately owns durable enrichment jobs, outbox delivery and worker
recovery. Neither W4 nor W5 is production-ready at this stage.
