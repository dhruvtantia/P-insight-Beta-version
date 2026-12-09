# Completed-Step Gap Audit (2026-12-08)

Scope: previously accepted W0-W3 controls and the implemented slices of draft
W4 PR #54. This is not an audit of W5-W9 or a production-readiness claim.
Tests used synthetic data only. The main checkout, paid services and existing
W1 Docker volume were not changed.

## Highest-priority findings

| Priority | Step | Gap and consequence | Disposition |
| --- | --- | --- | --- |
| P1 | W4 implemented slice | The wizard let a user change column mapping, then displayed the old auto-detected preview. The confirmed financial values could differ from what the user reviewed. | Fixed in PR #54 candidate: selected mapping is validated and reparsed before final preview; tests prove changed values and invalid mapping handling. |
| P1 | W4 implemented slice | Preview claimed every row would import, although V2 skips invalid rows. Errors beyond the first six rows were invisible before confirm. Optional data was described as guaranteed Yahoo enrichment. | Fixed in PR #54 candidate: full-file classifier counts match confirm, bounded diagnostics cover later rows, import button uses accepted count, and enrichment copy states uncertainty. |
| P2 | W3 accepted read contract | `verify_active_projection` compares only ticker, quantity and average cost. A changed `currency`, `asset_class`, purchase date or notes can pass the guard even though the accepted revision differs. Currency/asset-class drift can change financial interpretation. | Open. Define which fields are immutable across every source, then add mutation tests and extend the guard in a separate W3-scoped PR. Do not change the revision contract casually inside W4. |
| P2 | W0 acceptance tooling | `check_workable_core.py --stage core` always fails and reports that W2-W9 are unimplemented, even though W2/W3 have passed their own gates. The W1 report checks backend and runtime, but not the frontend or W2/W3 contracts. | Open. Keep the full-core gate fail-closed until its actual exit criteria pass; update its progress text and add stage-specific evidence to avoid a misleading single green/red badge. |
| P2 | Completed-step verification | The repo has no automated browser journey for upload mapping, import, dashboard and logout. Backend integration and a production build cannot prove the visible wizard works in a browser. | Open. Add a pinned browser test harness when the W8 frontend journey is implemented; meanwhile do not label the workflow browser-verified. |
| P3 | Existing frontend | Three hook-dependency warnings remain. Advisor `sendQuery` uses `messages` but does not depend on it, which can send stale conversation history; the other two warnings need module-specific review. | Open, outside W0-W4 import scope. Fix with focused advisor/watchlist/fundamentals tests, rather than masking the lint rule. |

## Evidence and checks

- Backend: 810 tests passed, including new selected-mapping, invalid-mapping,
  authentication and preview/confirm count regressions. CI-scoped Ruff passed.
- Frontend: TypeScript check, lint and production build passed. Lint reported
  the three warnings listed above. Generated OpenAPI and TypeScript types were
  refreshed after the parse contract change.
- Frontend security regression tests: advisory fixture 4/4, patch 6/6,
  remediation 56/56, license 27/27 and lint gate 7/7 passed. The current npm
  advisory gate returned clean on this date. Local Node is 24.22.3, not the
  pinned 24.19.0; the toolchain rejection suite needs exact-version CI proof.
- Disposable Docker project: empty PostgreSQL migrated to head; API and worker
  became healthy; W2 synthetic two-user isolation passed; selected-mapping
  HTTP preview reported one accepted and one rejected row; repeated V2 confirm
  returned the same portfolio; the other user received 404; the import
  survived a database restart. That project and its synthetic volume were
  removed afterward.

The W4 candidate remains a draft. Original source bytes, complete field
grammar, adversarial files and ingress limits are still explicit W4 gates in
`W4_IMPORT_CONTRACT.md`; durable jobs belong to W5. These are planned work,
not defects newly discovered in accepted W0-W3 steps. No real-user-data or
production deployment test was attempted.
