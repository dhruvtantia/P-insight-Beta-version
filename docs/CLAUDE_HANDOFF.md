# Project handoff for independent review

This repository is the full Git history of P-Insight. Start by inspecting the
application and reproducing the owner's issues. Treat earlier automated test
results as evidence about their tested cases, not product acceptance.

## Versions

- `main` at `c2a31dfea46775474bf8961a9858988adb4d4b03` contains the merged
  W0–W8 work. This is a useful comparison point, not a confirmed working app.
- Draft pull request #63 and `codex/w9-local-rehearsal` contain W9. W9 is not
  merged into `main`.
- This handoff branch includes W9, the local reliability commits, and the later
  broker planning and synthetic Zerodha preview. The broker preview has its own
  local SQLite database. It is not integrated into the W9 dashboard.

## Issues reported by the owner

- CSV and Excel upload failed in their actual local walkthrough. The exact
  source files and failure mode have not been reproduced. Current code accepts
  CSV and a single XLSX sheet. PDF, XLS and multiple sheets are unsupported.
- Simulation, Indian company search, pie charts, top holdings and portfolio
  weights were expected from the earlier app. Some older code remains, but
  navigation and feature gates hide portions of it. Inspect the baseline Git
  history before restoring anything. Verify data and UI behavior with the owner.
- No broker has been verified using a real account. The Zerodha preview is a
  fictional test flow with a separate personal connector. Do not infer that it
  is approved for multiuser use or for the owner's access from Canada.
- The owner is a temporary resident in Canada with an Indian Zerodha account.
  Their data residency preference is India. No cloud service has been set up.

## Suggested first review

1. Clone this repository and inspect `main`, W9 and this branch separately.
2. Reproduce file upload failures with anonymized copies of the owner's real
   export formats. Add focused regression cases before changing parsers.
3. Walk the app in a browser and compare the navigation and expected features
   against the pre-W0 history. Record gaps and prioritize with the owner.
4. Review security, account ownership, import revisions and the synthetic
   broker preview independently. Keep any real account credentials out of Git.
5. Agree on a small accepted user journey, then ship it in reviewed increments.

## Local data

Git intentionally excludes `.local-runtime`, `.local-backups`, `.local-reports`,
environment files, database files, dependencies and credentials. Cloning the
repository will not restore private local portfolios or backups. Preserve the
original computer and its ignored files until the handoff has been checked.
Do not put any real portfolio or secret into this public repository.

## Start a Claude session

Ask Claude to inspect this document, `docs/BROKER_IMPORT_PLAN.md`,
`docs/ZERODHA_PREVIEW.md`, `docs/LOCAL_APP.md` and the Git history. Ask it to
confirm the current branch and identify any code that is not on `main`. Have
it reproduce the owner's reported failures before making broad changes.
