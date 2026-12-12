# Local app reliability acceptance — 2026-12-12

The synthetic local profile now packages the frontend, API, durable worker,
PostgreSQL and a fixed-target loopback gateway. Start, check, stop, backup,
restore and deliberate reset are documented in [the local app guide](../LOCAL_APP.md).
No paid cloud service, real identity provider, feed, email service or deployment
was connected. W9 PR #63 remains unmerged.

## Result and changes

- Startup builds pinned images, checks ports, migrates/seeds without overwriting
  modified fixtures and verifies the full application. Cached startup needs only
  host Python and local Docker. Stop retains the named database volume.
- Application containers use the internal private network. A small TCP gateway
  exposes only `127.0.0.1:3009` and `127.0.0.1:58009`. Native checks confirm the
  API/frontend have no internet default route. Provider credentials are absent
  and live/deferred features are disabled. Docker logs have bounded rotation.
- Lifecycle commands use an exclusive lock, refuse remote Docker endpoints and
  never kill an unknown port owner. Port checks reuse recently closed addresses
  while still detecting an active listener, fixing a TIME_WAIT restart failure.
- Backups quiesce writers, stream a PostgreSQL dump, record bounded metadata and
  hashes, and publish atomically into private ignored storage. Failed dumps do
  not publish partial archives and resume previously running app services.
- Restore validates the archive before maintenance, makes a safety copy, upgrades
  and verifies a quarantine database, reconciles newer erasures, promotes using
  transactional database renames and checks readiness before final acceptance.
  A durable journal recovers interrupted promotion. Session epochs reject old
  browser tokens after restore while remaining stable across normal stop/up.
- Reset requires explicit confirmation and a safety backup even if containers
  were removed earlier while the named volume remained. W1's volume is separate.

## Verification

The full W0–W9 gate passed all **30 checks** on runtime commit
`d95a7dd6cf403e8ed5955d87252804cfbc0b672e`, tree
`f2e52924de485541accfef959e5623753c9baabe`:

| Coverage | Result |
| --- | --- |
| Backend tests | 1,865 passed; 34 existing non-failing warnings |
| Frontend contract/state/tooling tests | 164 passed |
| Native W4–W9 PostgreSQL groups, including the integration audit | 98 passed |
| W8 and W9 browser scenarios | 19 passed, desktop/mobile and accessibility |
| Root tooling tests | 47 passed |
| Frontend lint/build/types/generated API | Passed |
| Backend dependency integrity, lock exports and advisories | Passed |
| Frontend dependency audit and committed-history secret scan | Passed |

The gate resumed from nine successful exact-source checks after the first browser
attempt lacked the bundled browser executable. Installed Chrome was selected.
A subsequent overlapping browser run lost its isolated Next process after its
first scenario timed out; its cause was not established. With other local stacks
stopped, all 18 W8 assertions passed without relaxing timeouts or assertions, and
the remaining gate completed. This is functional regression evidence, not load
or capacity qualification. Private runtime diagnostics are now retained before
cleanup on future browser failures, including pre-cleanup process exit states;
a log-writing failure cannot block cleanup.

Sanitized local gate evidence is
`.local-reports/20261212T220613359988Z-w9.json`; it identifies the earlier report,
source tree, child reports and successful cleanup. The first nine passing checks
were retained only after matching their names, successful exits and unchanged
commit; all remaining checks executed successfully. No failed check was relabeled
as passed.

An additional disposable packaged-app rehearsal passed **14 checks**:
startup/readiness; loopback access with isolated app networking; atomic promotion
and rollback; two-owner CSV/XLSX imports and original bytes; protected backup and
service resumption; stop/up persistence; corrupt-archive rejection; invalid dump
rejection in quarantine with recovery; verified restore and stale-session
rejection; actual SIGKILL after promotion followed by recovery; preservation of
newer erasures and the other owner's originals; reset protection after container
removal; final readiness; and removal of owned test resources. Its report is
`.local-reports/local-app-acceptance.json`.

The corrected rehearsal pauses writers around its direct database-rename probe,
matching the real restore path, and ensures distinct free test ports. Those
harness-only corrections and browser failure diagnostics are saved after the
gated runtime commit; application code, Compose and runtime images are unchanged.
The corrected rehearsal and diagnostic browser harness ran from private copies
while the committed source remained fixed for regression provenance.

The packaged app also passed real Chrome **159.0.8154.59** smoke checks for both
synthetic accounts at 1440px and 390px: login, dashboard, reload, holdings and
account controls, with zero page exceptions or external browser requests.
Screenshots were inspected. Evidence: `.local-reports/local-app-browser.json`.
The existing W9 users, portfolio rows, holdings and original-upload hashes matched
before and after switching to the unified launcher. A protected safety backup is
retained in `.local-backups/w9/`. The original W9 volume was never reset or used
for destructive drills. W1 is stopped with its volume retained.

## Owner acceptance still required

Use the [fictional CSV](../fixtures/local-portfolio.csv), both synthetic identities
and the [local personal-acceptance checklist](../LOCAL_FIRST_PERSONAL_ACCEPTANCE.md).
Record everyday workflow feedback before expanding features or preparing hosting.
The current profile is deliberately synthetic and uses a development frontend;
it is not real-user authentication or a production release. Backups are local,
unencrypted and trusted-input recovery; a separate disk is needed for disk-loss
protection. Public availability, real records, India data-location review and
external services remain separate decisions.
