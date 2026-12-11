# W0–W7 ordered code-review record

Started: 2026-12-11. Reviewer: Codex, at the owner's request.
Review baseline: audit #60 `f26ff2a58423be3ae124f986d7989d040535b4d5`.
This records an agent code review and verification; owner merge authorization
and any required independent approval remain separate decisions.

Review the existing stack in order. For each confirmed new defect, reproduce it
before editing, retain a focused regression, check adjacent behavior, and record
the final disposition here and in GitHub. Followups are isolated above #60;
existing W4–W7 and audit heads are retained. Use synthetic inputs and disposable
proof databases, retaining the W1 and backup volumes. W8/W9 remain deferred.

| Order | Scope / reviewed source | Review state | Evidence and disposition |
| --- | --- | --- | --- |
| A | W0–W3 foundations; merged #48/#49/#53/#55 and current audit repairs | In progress | Runtime/configuration, identity, owner/source/revision boundaries |
| B | W4 #54 `efd8e99c7947d7867a51339037c49099f816d4a0` plus audit dependencies | Pending | Bounded parsing, canonical classification, original bytes, receipts, retries and rollback |
| C | W5 #56 `ce3bed0ae1e559e100a5405e23ea1f5fb8092a6e` plus audit dependencies | Pending | Job/outbox state machine, lease/heartbeat/attempt budgets, crash and publication fences |
| D | W6 #57 `c2355bbad168b9c40ae9f10f912e194669169232` plus audit dependencies | Pending | Observation contracts, provider budgets, current-run selection and disabled external feeds |
| E | W7 #58 `7bfa92ac8e8cf4559a8080f3b1b439d5b382b60f` and audit #60 | Pending | Decimal ledger, provenance/read pinning, exact and nullable API/UI values, repaired lock ordering |
| F | Combined stack and followups | Pending | All findings resolved; complete regression, final-source CI/reports and attachment checklist |

## Findings

New findings will include priority, trigger, invariant, regression evidence,
repair and affected review sessions. The prior audit's A01–A09 remain recorded
in [W0_W7_FINDINGS.md](W0_W7_FINDINGS.md), and must be reviewed as dependencies
of the original stage drafts rather than silently treated as already merged.

## Verification and GitHub record

Record actual focused and full check outcomes, tested source identity and report
cleanup evidence before completing the review handoff. Check the entire
base-to-head diff, including newly added files. GitHub issue #59 owns review
outcomes and the proposed attachment order. A recorded code-review outcome
does not represent a scheduled meeting or a fabricated independent approval.
