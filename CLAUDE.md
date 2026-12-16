# P-Insight: guide for Claude sessions

Portfolio analytics for **Indian retail investors**. The owner (Dhruv) moved the project from Codex to Claude on 2026-12-15 and wants a launchable product. Read `docs/CLAUDE_AUDIT_2026-12-15.md` first. It is the full audit, feature gap table and broker plan.

## Product decisions (owner, 2026-12-15)

- **Broker login is the primary way to get a portfolio in** (Indian brokers via API). File upload (CSV/XLSX) stays, but as a secondary path.
- Original product vision: `docs/product-functional-specification.md` (22 features). That list is the roadmap. Do not invent a parallel numbering scheme.
- Must-have analytics: beta, 1-year standard deviation of returns, return / XIRR / CAGR, HHI, diversification score, concentration ratio, top-5 holdings table, holdings table, weight simulation.
- **Every metric gets an ⓘ hover help** showing the full name plus a one-line meaning. Use `TooltipHelp` (`frontend/src/components/common/TooltipHelp.tsx`) and add an entry to `METRIC_TOOLTIPS` in `frontend/src/constants/index.ts`.
- Portfolio data stays in India (`docs/DATA_RESIDENCY.md`). Minimise spending until there is income.
- Stay a **tracking and analytics** tool. Do not write buy/sell recommendation copy (SEBI investment-adviser rules).

## Where things live

- Backend: `backend/app` (FastAPI). Analytics: `app/analytics`, `app/optimization`. Pages: `frontend/src/app`.
- Pre-Codex baseline for comparison: git commit `95222f6` (22 Jul 2026). Use `git show 95222f6:<path>`.
- Hidden features are gated by `frontend/src/lib/navCatalog.ts` (page catalogue; shown or blocked by the backend feature registry), `components/layout/CoreFeatureGate.tsx` and the `FEATURE_*` / `LIVE_API_ENABLED` settings in `compose.w9.yml` and `backend/app/core/config.py`. Check these before assuming a feature is "broken".
- The Zerodha preview (`backend/broker_preview`, `frontend/broker-preview`, `./scripts/zerodha`) is separate from the main app and uses synthetic data.
- Local app: `docs/LOCAL_APP.md` (needs Docker Desktop). Toolchain: Python 3.12, Node 24, pnpm (`docs/BUILD_DELIVERY.md`).

## Rules for working here

1. **Never put real portfolios, broker tokens, API keys or `.env` files in git or in chat.** Broker secrets stay server-side and in memory until encrypted storage is designed.
2. **No trade, transfer or order code.** The app only reads holdings.
3. Never connect real broker accounts to W9, CI or any shared machine. Ask the owner first (Kite terms limit use to India; the owner is in Canada).
4. Work on a branch, not on `main`. One feature per branch. Do not push or merge without being asked.
5. Prove a fix with a test or a run of the app. Do not claim "works" from reading code. Say what was and was not run.
6. Compare against the July baseline before restoring or deleting anything. Do not delete Codex work without a reason the owner has seen.

## Behaviour guidelines (adapted from Karpathy)

- **Think before coding.** State assumptions. If something is unclear or there are several readings, ask or present them. Push back when a simpler approach exists.
- **Simplicity first.** Write the minimum code that solves the problem. No speculative features, abstractions for single use, or configurability nobody asked for.
- **Surgical changes.** Touch only what the task needs. Match existing style. Mention unrelated dead code instead of deleting it. Remove only what your own change made unused.
- **Goal-driven execution.** Turn each task into a check you can run (reproduce the bug in a test, then make it pass). Give a short plan with a verification for each step.

## Skills installed in `.claude/skills`

From obra/superpowers: `brainstorming`, `writing-plans`, `executing-plans`, `test-driven-development`, `systematic-debugging`, `verification-before-completion`, `requesting-code-review`, `receiving-code-review`, `using-git-worktrees`, `finishing-a-development-branch`, `dispatching-parallel-agents`, `subagent-driven-development`.
From mattpocock/skills: `grill-with-docs`, `domain-modeling`, `to-spec`, `to-tickets`, `improve-codebase-architecture`.
From the Karpathy guidelines repo: `karpathy-guidelines`.

Suggested flow for a feature: `grill-with-docs` (settle the requirements against the spec) → `to-spec` → `writing-plans` → `test-driven-development` → `verification-before-completion` → `requesting-code-review` → `finishing-a-development-branch`. The brainstorming skill's optional "visual companion" server was removed on purpose; do not reinstall it.
