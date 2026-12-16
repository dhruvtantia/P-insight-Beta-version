# Personal dev profile

Runs the real app on your Mac (API on 8000, durable worker, frontend on 3000) with
**synthetic sign-in only**. No Docker needed. Do not import a real portfolio here.

```bash
scripts/dev_personal.sh start
```

Then open http://localhost:3000/login and pick a synthetic user.

```bash
scripts/dev_personal.sh status
```

```bash
scripts/dev_personal.sh stop
```

- First start builds the database with Alembic; this takes a few minutes. Later starts take seconds.
- Data lives in `.local-runtime/dev-personal/` (git-ignored). Delete that folder to start fresh.
- Logs: `api.log`, `worker.log`, `web.log` in the same folder.
- Needs `backend/.venv` and `frontend/node_modules`; the script prints the install command if the venv is missing.

## Known limit

Live prices stay unavailable: external market-data feeds are blocked outside test mode
(`backend/app/core/provider_policy.py`). The dashboard therefore shows allocation by cost,
labelled "By cost: prices not available yet". A price source is the next plan.

## Getting real-looking values without a feed

Include a `Current Price` column in the CSV or XLSX (a broker holdings export has last price). The import then shows market value, P&L and market-weight allocation. Use synthetic numbers in this dev profile; never a real portfolio.
