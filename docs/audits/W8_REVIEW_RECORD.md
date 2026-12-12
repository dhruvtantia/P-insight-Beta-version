# W8 review and attachment record

Review started 2026-12-11. PR #62, head `31d1581990bd3c541d3d312e692d69d0d45472d7`,
base `8a8e9cd91f9faab524dadae620077e61b2d12be1`. The owner authorized review,
repairs, merge and full post-merge regression before W9. No additional merge
confirmation is required for W8.

Scope: transport/session lifetime, shared selection, pending import/retry receipts,
private route gating, browser coverage, native acceptance and CI source/cleanup.
Baseline CI #132 passed 1,832 backend, 157 frontend, 83 native PostgreSQL, 18 browser
and 31 tooling checks. This review is an agent review, not independent human approval.

## Findings and ordered repair plan

1. R1: a delayed 401 for the same owner's old credential can expire the refreshed
   credential because the identity generation does not change on token refresh.
   Add a real transport regression and require both generation and credential to
   match before expiring a session.
2. R2: provider events can change or remove the identity during bootstrap; the
   subscription currently ignores these cases and can publish an older verified
   candidate. Exercise the real React provider, cancel obsolete verification,
   clear private state and verify the replacement before mounting private screens.
3. R3: after a lost import acceptance reply, recovery permits editing the saved
   mapping and can overwrite the only recoverable command envelope. Freeze that
   mapping during recovery and replay the original envelope; prove the browser
   cannot edit it while ordinary first imports remain editable.
4. R4: uncertain upload acceptance does not reconcile the shared portfolio list,
   although the server may already have changed the active portfolio. Require
   the selector to match the actual committed portfolio even before receipt
   recovery; reconcile on a current wizard failure as well as success.

Run focused failing-before/passing-after checks, then the full applicable gate.
Verify the revised exact-head CI and sanitized artifacts, merge with the expected
head pinned, verify tree/parents and rerun the complete suite on merged main.
W9 implementation starts only after that attachment proof passes.

## Repair results

R1 and all three real React lifecycle regressions failed before the fixes and now
pass. All 161 frontend checks, strict lint, production build/types, generated
contracts, advisory gate and the 484-identity license inventory pass. R3 is retained
in the desktop/mobile lost-acceptance browser case. Final clean-source acceptance,
CI artifact verification and post-merge attachment evidence are recorded in #43.
