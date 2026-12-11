# Upload Command Ownership and Compatibility

Current policy: W4 v1. Historical B03 behavior is superseded by the
[standalone import contract](W4_IMPORT_CONTRACT.md). All routes remain supported;
authenticated callers must now provide preview digest and retry command ID.

| Route | Input | Response/compatibility behavior |
| --- | --- | --- |
| POST /api/v1/upload/parse | File and optional selected column_mapping | Shared preview/counts, SHA-256 and fresh command ID |
| POST /api/v1/upload/v2/confirm | Reviewed file, mapping, source_digest, import_command_id | Canonical accepted result; preferred new UI command |
| POST /api/v1/upload/confirm | Same evidence/mapping | Legacy response adapter with additive portfolio/revision IDs; provider work is no longer inline |
| POST /api/v1/portfolio/upload | File, evidence and optional mapping | Simple response adapter; absent mapping uses the same detector/validator |
| POST /api/v1/portfolios/{id}/refresh | File, mapping, evidence; optional expected_revision_id | Atomic refresh and both snapshot IDs; retry returns original IDs |

Ownership comes only from the authenticated dependency, never from form/query
owner IDs or a filename. Every route uses the same canonical validation and
transactional acceptance. The caller retains the reviewed file, mapping, digest
and command ID when retrying. Changed input under a used key, superseded results
and deleted imports return 409. Different owners may use the same key.

A compatibility response is an acceptance receipt, not proof that enrichment
finished. Legacy enrichment detail/count fields are bounded and initially
unobserved; status routes report later outcomes. Durable jobs remain W5.

Auth-disabled single-user local compatibility may omit evidence: the server
derives a deterministic retry key instead of creating a duplicate silently.
This is not permitted as a staging/production identity mode. Existing unowned
data is not reassigned. Historical unkeyed pre-W4 imports have no fabricated
retry receipts.

Internal HTTP adapters call execute_import with explicit user_id. Direct
portfolio/broker services retain their documented module contracts; they do not
define another HTTP import path. The generated OpenAPI and TypeScript contracts,
frontend helpers and owner/retry acceptance tests are updated together.

No route retirement, merge, deployment or real-data use is authorized here.
