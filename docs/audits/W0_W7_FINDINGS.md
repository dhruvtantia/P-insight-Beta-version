# W0–W7 audit findings

Audit plan: [W0_W7_AUDIT_PLAN.md](W0_W7_AUDIT_PLAN.md).
Reproduction baseline: W7 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f`.
All five initial behavioral regressions failed against that implementation before
the fixes below. Local raw test logs remain outside tracked artifacts.

| ID | Priority / stages | Confirmed invariant violation | Repair and verification status |
| --- | --- | --- | --- |
| A01 | High / W3–W7 | Active-portfolio deletion commits private-data removal before replacement activation. An activation failure leaves the delete committed; an interleaving activation can leave ambiguous active state. | Repaired: one transaction and retained owner lock; rollback regression and native delete/activation proof pass. |
| A02 | High / W3–W7 | Direct save mutates portfolio rows before acquiring the owner lock, reversing the lock order used by W7 reads and W5 workers. | Repaired: owner lock precedes active-portfolio writes; focused and native direct-save/read proof pass. |
| A03 | High / W2/W6/W7 | The observation endpoint's auth-disabled compatibility scope can expose an owned portfolio's stored observations while the W7 core correctly returns 404. Observation selection also lacks the coherent read locks. | Repaired: shared owner/portfolio read locks, unowned-only legacy scope, bounded busy recovery; focused/native proofs pass. |
| A04 | Medium / W6/W7 | Since-purchase math independently uses binary floats and aggregate rounding. A quantity of 1.005 at cost/price 1 shows 1.00 there and 1.01 in the W7 ledger; per-position values also disagree. | Repaired: reuse the accepted-position ledger and pinned provenance; preserve currency refusal and history feature boundary; focused/native parity passes. |
| A05 | Medium / W3 | Whitespace-only create/rename requests pass length validation and persist blank display names. | Repaired: shared bounded, nonblank normalization at API/service boundaries; validation and native checks pass. |
| A06 | Medium / W0 | Execution status, feature records and GitHub module issues still describe old W3–W7 states despite completed local/CI evidence. W3's old W5 handoff stage list also differs from the implemented four-stage workflow. | Repository stocktake/records reconciled; review agendas are in GitHub issue #59; execution tracker reconciliation follows final evidence. |
| A07 | Medium / W3 | Non-object or non-finite legacy metadata can violate the object schema or break response serialization. Four valid non-object JSON cases reproduced the schema mismatch. | Repaired: project only finite JSON objects, preserve original stored text; validation regressions pass. |
| A08 | Medium / W6/W7 UI | Since-purchase UI rounded paise/large totals for display, omitted partial coverage and converted unavailable return percentages to `0%`. Two SSR checks reproduced these errors. | Repaired: exact amount/return helpers, explicit coverage and normalized price provenance; both SSR checks pass. |
| A09 | Low / adjacent UI | Existing hook dependency warnings included advisor callbacks holding old conversation state after messages changed. Threshold columns and quote sorting also captured unlisted dependencies. | Repaired without feature enablement: current message dependencies, stable threshold columns and quote-sort closure scope; full frontend checks required. |

## Explicit deferrals

W8 browser journeys/session UX and W9 release/account-request fulfillment remain
separate stages. Deferred history/risk/quant methodology is not being promoted into
R1. This audit verifies their boundaries and compatibility; it does not certify
those modules' financial methodology. Existing backend deprecation and frontend
hook warnings must remain visible unless a specific fix is independently proved.
