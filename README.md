# Personal Finance & Email Monitor

A locally hosted, cross-OS (Windows & Linux) Python tool for tracking Chase checking and savings activity alongside `Banking`-labeled Gmail alerts in a local SQLite database.

The design keeps deterministic ledger math separate from the planned local AI advisory layer: Python handles parsing, deduplication, balances, and calculations using exact integer cents, while a future local Ollama model will read only sanitized JSON summaries to suggest ways to cut spending and make progress toward debt-settlement, savings, and 401(k) goals.

## Scope & Non-Goals

- **Read-only everywhere:** No bank write access, transfers, or automated trading; Gmail uses `gmail.readonly` only (no sending, editing, or deleting messages).
- **Local-first storage:** Runs locally on your own machine with no public web server or external finance aggregator required in Phase 1.
- **Cash-flow math only:** Tracks balances, spending, settlement progress, savings targets, and 401(k) snapshots—not regulated tax or investment advice.

## Current Features

- **SQLite Ledger (`db.py`):** Single-file database using `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = DELETE` (safe across Windows/Linux switches), integer cents for all money values, and basis points for percentages. Includes schema tables for `accounts`, `transactions`, `balance_snapshots`, `processed_emails`, `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`, plus automatic schema migrations.
- **Chase CSV Importer (`import_chase_csv.py`):** Idempotent importer for Chase checking and savings CSV exports. Handles UTF-8 BOMs, trailing commas, whitespace normalization, exact `Decimal`-to-cents conversion, internal checking/savings transfer detection, pending rows (blank `Balance`), stale pending row cleanup on overlapping re-imports, and daily balance snapshots.
- **Gmail Alert Ingestion (`ingest_gmail.py`):** Fetches `label:Banking` emails from `no.reply.alerts@chase.com` with sender/DMARC/DKIM/SPF checks, `RefreshError` re-login handling, configurable pacing (`--delay`), jittered exponential backoff for Gmail rate limits, and per-message commits.
  - **Parsed alerts:** Debit card transactions, direct deposits, outgoing transfers (with optional local tagging via `secrets/tags.json` and internal-transfer fallback), daily EOD summaries (including withdrawal/deposit breakdowns), low available balance alerts, overdrawn alerts, and Chase Overdraft Assist updates.
  - **Logged as ignored:** 30-day data-sharing reminders, overdraft/declined transaction notices, credit-report past-due alerts, statement-ready notices, credit summary notices, and new-device sign-in alerts.
  - **Reconciliation:** Links instant alerts to posted Chase CSV rows without double-counting, defers linking when a matching CSV pending row already exists, and creates temporary `gmail_alert` placeholders when no CSV row has arrived yet.
- **Read-Only Status Check (`status.py`):** Opens `finance.db` read-only (`?mode=ro`) to show latest balances by source (`csv_import`, `email_eod`, `email_available`, `manual`), transaction/pending counts, Gmail ingestion counts and ignored reasons, aged unmatched `gmail_alert` placeholders, top uncategorized outflow merchants, and tracking-table status.

## Repository Layout

```text
finance-monitor/
├── config.py             # Paths (DATA_DIR / FINANCE_DATA_DIR), Gmail settings, future LLM config
├── db.py                 # SQLite connection helper, schema, and migrations
├── import_chase_csv.py   # Idempotent Chase checking/savings CSV importer
├── ingest_gmail.py       # Read-only Gmail API ingestion and reconciliation
├── status.py             # Read-only CLI status snapshot
├── test_gmail_auth.py    # Minimal Gmail OAuth smoke test
├── outline.md            # Full project plan and design notes
├── LICENSE               # GNU GPLv3
├── secrets/              # GITIGNORED: OAuth credentials, token, local maps/tag rules
└── data/                 # GITIGNORED: finance.db, imports/, digests/
```

## Setup

### 1. Python Environment & Dependencies

`db.py`, `import_chase_csv.py`, and `status.py` use only the Python standard library. `ingest_gmail.py` requires the Google API client packages:

```bash
python -m venv .venv
```

Activate the virtual environment:
- **Windows (PowerShell):** `.\.venv\Scripts\Activate.ps1`
- **Windows (CMD):** `.\.venv\Scripts\activate.bat`
- **Linux:** `source .venv/bin/activate`

Install dependencies:

```bash
pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

### 2. Gmail Label & OAuth Credentials

1. Create a Gmail label named `Banking` (`Finance` is reserved in Gmail) and filter alert emails from `no.reply.alerts@chase.com` into it.
2. Create a Google Cloud project, enable the **Gmail API**, configure the OAuth consent screen (`External`, scope `https://www.googleapis.com/auth/gmail.readonly`), and create a **Desktop app** OAuth client.
3. Download the client JSON to `secrets/credentials.json`.

> **Note:** While the Google Cloud app remains in **Testing** mode, Gmail refresh tokens expire every 7 days. `ingest_gmail.py` catches `RefreshError` and reopens the browser sign-in flow automatically when needed.

### 3. Optional Local Config Files (in `secrets/`)

Keep account-ending digits and personal provider names out of Git by placing them in `secrets/`:

- **`secrets/accounts.json`** — Maps the last 4 characters shown in Chase alerts to account names in SQLite (required for EOD summaries, available-balance alerts, and direct deposits):
  ```json
  {
    "1234": "Chase Checking",
    "5678": "Chase Savings"
  }
  ```
- **`secrets/tags.json`** — Optional case-insensitive substring rules for assigning categories and tags to parsed alerts without overwriting manual edits:
  ```json
  {
    "EXAMPLE_KEYWORD": {
      "category": "debt_settlement",
      "tags": ["settlement_draft"]
    }
  }
  ```

### 4. Initialize the Database

```bash
python db.py
```

By default, data lives under `data/`. To store `finance.db`, CSV imports, and future digests on a separate drive (such as a shared encrypted Windows/Linux volume), set the `FINANCE_DATA_DIR` environment variable.

## Usage Workflow

Close DB Browser for SQLite before running write commands (`import_chase_csv.py` or live `ingest_gmail.py`).

### 1. Import Chase CSV Exports

Download fresh CSV exports from Chase (using a date range that overlaps your previous export so pending charges get replaced cleanly), save them under `data/imports/`, and run:

```bash
python import_chase_csv.py data/imports/checking.csv --account "Chase Checking" --type checking
python import_chase_csv.py data/imports/savings.csv --account "Chase Savings" --type savings
```

### 2. Sync & Reconcile Gmail Alerts

Preview unseen messages without modifying the database:

```bash
python ingest_gmail.py --dry-run --show-unparsed-summary
```

Run live (default `--max-results 50`, `--delay 0.65` seconds between full fetches):

```bash
python ingest_gmail.py
```

Useful flags:
- `--max-results 0` — Inspect all matching messages (useful for backfills).
- `--reprocess-unparsed` — Re-fetch and re-parse messages currently marked `unparsed`.
- `--delay 0` — Disable the inter-request sleep for small batches (exponential backoff remains active).

### 3. Check Database Status

```bash
python status.py
python status.py --top 25 --stale-days 10
```

## Security & Privacy Notes

- Never commit `secrets/`, `data/`, `digests/`, `*.db`, `*.db-journal`, `*.csv`, or `.env`.
- Incoming emails are treated as untrusted input: HTML is parsed with `html.parser` (ignoring `<script>` and `<style>` blocks), sender authentication is checked via `Authentication-Results`, and monetary amounts are cross-checked between headline and table fields where both appear.
- Full-drive cross-OS encryption (VeraCrypt exFAT volume/container) is planned as the final Phase 1 step so the same data directory moves cleanly between Windows and Linux.

## Roadmap

### Phase 1 — MVP
- [x] Git repo, `.gitignore`, and GPLv3 license
- [x] Gmail `Banking` filter and read-only OAuth setup
- [x] SQLite schema and idempotent Chase checking/savings CSV importer
- [x] Gmail alert parsing, rate-limit backoff, and CSV reconciliation
- [x] Read-only CLI status snapshot (`status.py`)
- [ ] Seed `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`
- [ ] Add transaction categorization rules (`categorize.py`)
- [ ] Build deterministic analytics module (`analytics/`) generating scrubbed JSON summaries (including Form 1099-C awareness tracking and settlement draft safety checks)
- [ ] Select a local Ollama model (3B–4B `Q4_K_M`, `num_ctx=4096`) and generate `digests/YYYY-MM-DD.md`
- [ ] Automate runs via Windows Task Scheduler (and `cron` / `systemd` timer on Linux)
- [ ] Move `data/` (and optionally `OLLAMA_MODELS`) onto a VeraCrypt exFAT encrypted volume via `FINANCE_DATA_DIR`

### Phase 2 — Expansion
- [ ] Local email or offline `.eml` digest delivery
- [ ] Broader Gmail scope for subscriptions, renewals, price hikes, and itemized receipts
- [ ] Optional interactive Q&A over verified SQLite queries or `127.0.0.1`-only web dashboard

## License

Licensed under the [GNU General Public License v3.0](LICENSE).

## Local API

See [API.md](API.md) for the local HTTP API contract served by `frontend/localhost.py` (`127.0.0.1`-only with `X-Session-Token` session auth).

- **Status:** In transition from the frontend's initial `finance.vault` blob endpoints to direct SQLite (`finance.db`) endpoints.
- **Conventions:** Exact integer cents, negative outflows / positive inflows, ISO `YYYY-MM-DD` dates, and string IDs.
- **Surface:** `GET /api/snapshot` (full UI dataset), `GET /api/status` (health & ingestion summary), targeted CRUD on `/api/accounts`, `/api/tx`, `/api/budgets`, `/api/bills`, and `/api/goals`, plus `POST /api/dismissed`.