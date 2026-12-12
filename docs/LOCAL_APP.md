# Personal synthetic local app

This profile runs the browser app, API, PostgreSQL and durable worker on your
computer. It needs Docker Desktop running and Python 3.12 or newer on macOS or
Linux (or WSL with local Docker integration). It does not need AWS, Supabase,
Vercel, paid feeds, API keys, a domain or a cloud account. The first image build
downloads public packages; the application containers have internal-only networks. A small fixed-target
TCP gateway exposes only loopback ports; it has no cloud credentials or provider
client. Docker Desktop must remain running while you use it.

Use synthetic or fully fictionalized portfolios. The two fixture identities are
for testing, not real-user authentication. The machine's location is not inferred
to be India. A separate reviewed private profile is required before real records.

## Everyday use

Run these from the repository directory:

```sh
python3 scripts/local_release.py up
python3 scripts/local_release.py check
```

Open [the local app](http://127.0.0.1:3009/login), choose either synthetic account,
and test uploads, review/confirmation, processing, saved holdings, switching and
account export. Use `127.0.0.1` consistently so browser storage has one origin.
A small [fictional CSV](fixtures/local-portfolio.csv) is included. XLSX is also
supported. Uploaded prices are examples; offline processing does not fetch live
prices or invent advanced analytics. The full feature roadmap remains separate.

The first build and frontend compilation can take several minutes. Subsequent
starts can reuse the built images:

```sh
python3 scripts/local_release.py up --no-build
python3 scripts/local_release.py status
python3 scripts/local_release.py stop
```

`up` builds the current source unless `--no-build` is supplied, migrates the
schema, seeds missing synthetic fixtures without overwriting your modifications,
and checks the four application components and local gateway. Stop before sleeping/restarting the computer;
after restarting Docker Desktop run `up --no-build`. Closing the browser does not
stop services. `stop` shuts down services and **preserves data and backups**.
`check`/`status` are read-only readiness and data-integrity checks and return a
nonzero exit code if anything is missing, unhealthy or awaiting restore recovery.
An incomplete startup is not reported as success.

The named volume `pinsight-w9-local_data` contains the database, original upload
bytes, revisions and jobs. Do not delete this volume in Docker Desktop. A previous
W9 volume is reused. W1's separate volume is not used. Frontend containers can be
recreated without losing server data; browser preferences are not database data.
Avoid running the old separate frontend on port 3009. Busy ports are reported;
the launcher never kills their owner. No host Node/pnpm/backend environment is
needed to run this packaged profile.

## Back up and restore

```sh
python3 scripts/local_release.py backup
python3 scripts/local_release.py backups
python3 scripts/local_release.py restore /absolute/path/to/backup.zip --confirm-replace-local-data
```

Backups are timestamped files in `.local-backups/w9/`, private to your OS account
(directory mode 700, file mode 600), excluded from Git and Docker build contexts.
They contain the entire two-account synthetic database, including original upload
bytes and erasure metadata. Treat them as private; they are **not encrypted** or
per-account exports. Copy selected files to a trusted separate disk if you want
protection against losing this computer. Same-disk backups protect against app
mistakes, not disk loss. The launcher never deletes old backups automatically;
review available disk space and remove unwanted copies deliberately.

Backup briefly stops browser/API/worker writes, creates a PostgreSQL custom dump,
records sizes and SHA-256 checksums, and atomically publishes the completed ZIP.
Previously running app services are resumed even if dumping fails. The database
may remain running if backup was requested while the app was stopped. Each
backup supports up to a 1 GiB database dump. Keep free disk space for a safety
backup, unpacked dump and temporary database during restore.

Restore requires explicit confirmation. It rejects damaged, oversized or foreign
profile archives before changing services, makes a new safety backup, restores
into an isolated quarantine database, upgrades/verifies its schema, checks source
hashes/ownership and carries forward newer account erasures. It then swaps database
names transactionally and checks the full app before deleting the old database.
Existing browser sessions expire after restoration; log in again. Only restore
backups you created and trust: checksums detect accidental corruption, not a
maliciously rewritten SQL dump. This is local synthetic recovery, not a production
backup/security system.

If restore is interrupted, keep `.local-runtime/w9/` and all backups. Run `up
--no-build` again. A durable journal rolls back an unaccepted promotion to the
original database, or finalizes a restore that already passed acceptance. Other
commands refuse a pending restore; `stop` is always available. An invalid or
ambiguous recovery state fails closed and preserves the remaining databases and
backups for investigation. Do not manually remove journals to bypass this check.
A pre-migration safety backup is also made when upgrading an existing schema.

## Troubleshooting and deliberate reset

The launcher reports failures with private diagnostics under `.local-runtime/w9/`.
Check that Docker Desktop is running, has free disk/memory, and that ports 3009
and 58009 are available. Remote Docker contexts are refused. Commands are locked
so a second lifecycle operation cannot overlap a backup or restore. Keep the
runtime directory private; it holds session-generation and recovery metadata.
Do not upload diagnostics or backups publicly without inspecting them.

To deliberately start with fresh synthetic fixtures:

```sh
python3 scripts/local_release.py reset --confirm-delete-synthetic-data
python3 scripts/local_release.py up --no-build
```

Reset first requires a successful safety backup of an existing database, then
removes this project's containers and data volume. Previously saved backup files
remain. It clears the test accounts' current data and erasure history; it is not
normal shutdown and should not be used to fix a login or startup problem.

## Acceptance evidence

`scripts/check_local_app.py` runs a disposable application project using free
loopback ports and its own volume. It tests source-byte persistence, stop/up,
backup/restore, corrupt archives, stale browser sessions, interruption recovery
and newer erasures. It removes only its own resources. Run with the repository's
backend test Python after building the local images. The existing W0–W9 regression
runner remains `scripts/check_workable_core.py --stage core`. Owner walkthroughs,
real-data review and hosted production readiness are separate gates.
