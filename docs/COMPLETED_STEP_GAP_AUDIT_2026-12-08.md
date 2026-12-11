# Completed-Step Gap Audit (2026-12-08)

Historical audit, updated 2026-12-10 with the W4 completion follow-up below.

## W4 completion follow-up

The original W4 findings below are historical. The current supported profile,
resource controls, compatibility command parity, private source lifecycle and
acceptance matrix are now implemented in [W4_IMPORT_CONTRACT.md](W4_IMPORT_CONTRACT.md).
The stage-specific runner now supports `--stage w4`, produces a sanitized
disposable PostgreSQL report and retains its evidence in CI. The full-core gate
remains fail-closed for W5–W9. Final exact-head verification is recorded in
[M5.md](features/M5.md) and draft PR #54. Browser, durable-job and hosted-operation
acceptance have not been relabelled as completed W4 work.

Scope: previously accepted W0-W3 controls and the implemented slices of draft
W4 PR #54. This is not an audit of W5-W9 or a production-readiness claim.
Tests used synthetic data only. The main checkout, paid services and existing
W1 Docker volume were not changed.

## Highest-priority findings

| Priority | Step | Gap and consequence | Disposition |
| --- | --- | --- | --- |
| P1 | W4 implemented slice | The wizard let a user change column mapping, then displayed the old auto-detected preview. The confirmed financial values could differ from what the user reviewed. | Fixed in PR #54 candidate: selected mapping is validated and reparsed before final preview; tests prove changed values and invalid mapping handling. |
| P1 | W4 implemented slice | Preview claimed every row would import, although V2 skips invalid rows. Errors beyond the first six rows were invisible before confirm. Optional data was described as guaranteed Yahoo enrichment. | Fixed in PR #54 candidate: full-file classifier counts match confirm, bounded diagnostics cover later rows, import button uses accepted count, and enrichment copy states uncertainty. |
| P2 | W3 accepted read contract | `verify_active_projection` compared only ticker, quantity and average cost. A changed `currency`, `asset_class`, purchase date or notes could pass the guard even though the accepted revision differed. Currency/asset-class drift could change financial interpretation. | Fixed in reviewed and merged PR #55. Review also caught a NULL-value bypass and preserved legacy nullable backfills. Exact-head CI #92 and post-merge main CI #95 passed. |
| P2 | W0 acceptance tooling | `check_workable_core.py --stage core` always fails and reports that W2-W9 are unimplemented, even though W2/W3 have passed their own gates. The W1 report checks backend and runtime, but not the frontend or W2/W3 contracts. | Open. Keep the full-core gate fail-closed until its actual exit criteria pass; update its progress text and add stage-specific evidence to avoid a misleading single green/red badge. |

## Evidence and checks

- Backend: 834 tests passed on the combined W3/W4 branch, including selected
  mapping, preview/confirm count, structural parser and revision-drift
  regressions. CI-scoped Ruff and exact-head CI #96 passed.
- Frontend: TypeScript check, lint and production build passed. Lint reported
  three existing hook-dependency warnings. Generated OpenAPI and TypeScript
  types were refreshed after the parse contract change.
- Frontend security regression tests: advisory fixture 4/4, patch 6/6,
  remediation 56/56, license 27/27 and lint gate 7/7 passed. The current npm
  advisory gate returned clean on this date. Local Node is 24.22.3, not the
  pinned 24.19.0; exact-version frontend CI passed on reconciled W4 head
  `fd557a8`.
- Disposable Docker project: empty PostgreSQL migrated to head; API and worker
  became healthy; W2 synthetic two-user isolation passed; selected-mapping
  HTTP preview reported one accepted and one rejected row; repeated V2 confirm
  returned the same portfolio; the other user received 404; the import
  survived a database restart. That project and its synthetic volume were
  removed afterward. A second disposable combined W3/W4 PostgreSQL proof
  accepted a mapped import and refused a deliberately corrupted currency on
  the holdings route; its project and volume were also removed.

The W4 candidate remains a draft. Original source bytes, complete field
grammar, adversarial files and ingress limits are still explicit W4 gates in
`W4_IMPORT_CONTRACT.md`; durable jobs belong to W5. These are planned work,
not defects newly discovered in accepted W0-W3 steps. No real-user-data or
production deployment test was attempted. A browser journey belongs to the
later W8 frontend stage, so the current upload UI is not browser-verified.
The advisor hook warning may affect multi-turn chat but is outside this
completed-step import/revision scope and needs separate module tests.
