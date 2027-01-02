# Personal Finance & Email Monitor

A locally hosted, cross-OS (Windows & Linux) personal finance tracker built around a single-source-of-truth SQLite database (`finance.db`), multi-bank CSV imports, optional Gmail alert ingestion, and a `127.0.0.1`-only web dashboard.

The design keeps deterministic ledger math separate from the planned local AI advisory layer: Python handles parsing, deduplication, balances, and calculations using exact integer cents, while a future local Ollama model will read only sanitized JSON summaries to suggest ways to cut spending and make progress toward debt-settlement, savings, and 401(k) goals.

## Scope & Non-Goals

- **Read-only everywhere:** No bank write access, transfers, or automated trading; optional Gmail sync uses `gmail.readonly` only (no sending, editing, or deleting messages).
- **Local-first storage:** Runs locally on your own machine with no public web server or external finance aggregator required in Phase 1.
- **Cash-flow math only:** Tracks balances, spending, settlement progress, savings targets, and 401(k) snapshots—not regulated tax or investment advice.

## Current Features

- **SQLite Ledger (`db.py`):** Single-file database using `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = DELETE` (safe across Windows/Linux switches), integer cents for all money values, and basis points for percentages. Includes 11 tables (`accounts`, `transactions` with `to_account_id`, `balance_snapshots`, `processed_emails`, `budgets`, `recurring_bills`, `dismissed_recurring`, `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`) plus automatic schema migrations.
- **CSV Importers:**
  - **On `main` (`import_chase_csv.py`):** Idempotent Chase checking/savings CSV importer handling UTF-8 BOMs, trailing commas, whitespace normalization, exact `Decimal`-to-cents conversion, internal checking/savings transfer detection, pending rows (blank `Balance`), stale pending cleanup on overlapping re-imports, and daily balance snapshots.
  - **Pending PR (`csv_import.py` + refactored `import_chase_csv.py`):** Extracts reusable import functions for `POST /api/import-csv` and adds auto-detected **Deseret First** CSV support (5-decimal `Decimal` parsing rejecting sub-cent precision, `Transaction ID`-based deduplication, conservative category mapping, and in-place pending → posted promotion).
- **Optional Gmail Alert Ingestion (`ingest_gmail.py`):** Strictly optional real-time layer for Chase users (non-Gmail setups work fully via CSV and manual entry). Fetches `label:Banking` emails from `no.reply.alerts@chase.com` with sender/DMARC/DKIM/SPF checks, `RefreshError` re-login handling, configurable pacing (`--delay`), jittered exponential backoff for Gmail rate limits, and per-message commits.
  - **Parsed alerts:** Debit card transactions, direct deposits, outgoing transfers (with optional local tagging via `secrets/tags.json` and internal-transfer fallback), daily EOD summaries, low available balance alerts, overdrawn alerts, and Chase Overdraft Assist updates.
  - **Logged as ignored:** 30-day data-sharing reminders, overdraft/declined transaction notices, credit-report past-due alerts, statement-ready notices, credit summary notices, and new-device sign-in alerts.
  - **Reconciliation:** Links instant alerts to posted Chase CSV rows without double-counting, defers linking when a matching CSV pending row already exists, and creates temporary `gmail_alert` placeholders when no CSV row has arrived yet.
- **Read-Only Status Check (`status.py`):** Opens `finance.db` read-only (`?mode=ro`) to show latest balances by source (`csv_import`, `email_eod`, `email_available`, `manual`), transaction/pending counts, Gmail ingestion counts and ignored reasons, aged unmatched `gmail_alert` placeholders, top uncategorized outflow merchants, and tracking-table status. Supports `--json` (including a `data_version` token shared with `GET /api/status`) and UTF-8 I/O on Windows.
- **Synthetic Demo Seeder (`seed_demo.py`):** Generates a full ~12-month demo database under `FINANCE_DATA_DIR` (refusing to write to the default `data/finance.db` without `--allow-default-db`) with realistic accounts, posted/pending/placeholder rows, budgets, recurring bills, dismissed suggestions, Gmail health metadata, and non-Chase tracking tables.
- **Local Web Dashboard (`frontend/`):** Vanilla JS/CSS UI (`frontend/dist/app.js`, tracked in Git) with `Overview`, `Accounts`, `Transactions`, `Budgets`, `Recurring` (with detection + dismissal), `Goals`, `Debt`, `Retirement`, `Gmail activity`, dark mode, pending/Gmail badges, and 30-second `data_version` polling.
  - **Transition note:** `frontend/dist/app.js` already targets the SQLite contract in `API.md` (with a temporary `vault.js` fallback), while `frontend/localhost.py` on `main` still serves the legacy `finance.vault` endpoints until the SQLite API adapter lands.

## Repository Layout

```text
finance-monitor/
├── API.md                # Local HTTP API contract for frontend/localhost.py
├── config.py             # Paths (DATA_DIR / FINANCE_DATA_DIR), Gmail settings, future LLM config
├── db.py                 # SQLite connection helper, 11-table schema, and migrations
├── import_chase_csv.py   # Idempotent Chase checking/savings CSV importer
├── ingest_gmail.py       # Optional read-only Chase Gmail API ingestion and reconciliation
├── status.py             # Read-only CLI status snapshot (--json supported)
├── seed_demo.py          # Synthetic demo database generator (for dev/testing)
├── test_gmail_auth.py    # Minimal Gmail OAuth smoke test
├── outline.md            # Project plan, encryption strategy, and roadmap
├── LICENSE               # GNU GPLv3
├── frontend/
│   ├── Open.html         # Local dashboard shell (CSP + session token placeholder)
│   ├── Start.cmd         # Windows launcher (runs python -I -B localhost.py)
│   ├── localhost.py      # 127.0.0.1 HTTP server (SQLite API adapter next)
│   └── dist/             # TRACKED: app.js, vault.js (fallback), style.css, Inter fonts
├── secrets/              # GITIGNORED: OAuth credentials, token, local maps, dashboard_auth.json
├── data/                 # GITIGNORED: real finance.db, imports/, digests/
└── demo_data/            # GITIGNORED: synthetic database created by seed_demo.py
```

*Pending / planned files not yet on `main`: `csv_import.py` (pending PR) and `migrate_vault.py` (direct `COVE01` vault decryption).*

## Setup

### 1. Python Environment & Dependencies

Core tools (`db.py`, `import_chase_csv.py`, pending `csv_import.py`, `status.py`, `seed_demo.py`, and `frontend/localhost.py`) use only the **Python standard library** (Python 3.10+).

```bash
python -m venv .venv
```

Activate the virtual environment:
- **Windows (PowerShell):** `.\.venv\Scripts\Activate.ps1`
- **Windows (CMD):** `.\.venv\Scripts\activate.bat`
- **Linux:** `source .venv/bin/activate`

Optional packages:
- **Gmail alert ingestion (`ingest_gmail.py` only):**
  ```bash
  pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
  ```
- **One-off legacy vault migration (`migrate_vault.py`, planned):** will use `cryptography` to decrypt `finance.vault` directly without writing plaintext JSON to disk.

### 2. Initialize the Database

```bash
python db.py
```

By default, data lives under `data/`. To store `finance.db`, CSV imports, and future digests in another folder—such as a mounted VeraCrypt `.hc` container (`exFAT`, 50–250 MB) shared across Windows and Linux—set `FINANCE_DATA_DIR`.

### 3. Quick Start With Demo Data (Recommended for UI Dev)

No bank exports, Gmail OAuth, or VeraCrypt container are needed to develop against synthetic data:

```powershell
# PowerShell
$env:FINANCE_DATA_DIR='./demo_data'
python seed_demo.py --reset
python status.py
python status.py --json
```

```bash
# Linux / macOS
FINANCE_DATA_DIR=./demo_data python seed_demo.py --reset
FINANCE_DATA_DIR=./demo_data python status.py
```

Useful `seed_demo.py` flags: `--db <path>`, `--reset`, `--today YYYY-MM-DD`, and `--allow-default-db` (required to bypass the guard protecting `data/finance.db`).

### 4. Optional: Gmail Label, OAuth & Local Config Files (Chase Only)

Skip this section if you only import CSVs.

1. Create a Gmail label named `Banking` (`Finance` is reserved in Gmail) and filter alert emails from `no.reply.alerts@chase.com` into it.
2. Create a Google Cloud project, enable the **Gmail API**, configure the OAuth consent screen (`External`, scope `https://www.googleapis.com/auth/gmail.readonly`), and create a **Desktop app** OAuth client.
3. Download the client JSON to `secrets/credentials.json`.

> **Note:** While the Google Cloud app remains in **Testing** mode, Gmail refresh tokens expire every 7 days. `ingest_gmail.py` catches `RefreshError` and reopens the browser sign-in flow automatically when needed.

Optional local config files in `secrets/`:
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

## Usage Workflow

Close DB Browser for SQLite before running write commands (`import_chase_csv.py`, pending `csv_import.py`, or live `ingest_gmail.py`).

### 1. Import Bank CSV Exports

Download fresh CSV exports (using an overlapping date range so pending charges get cleared cleanly), save them under `data/imports/`, and run:

```bash
python import_chase_csv.py data/imports/checking.csv --account "Chase Checking" --type checking
python import_chase_csv.py data/imports/savings.csv --account "Chase Savings" --type savings
```

Once the pending multi-bank CSV PR merges, `csv_import.py` will auto-detect Chase and Deseret First exports (supporting `--account-id`, `--bank`, `--db`, and `--json`).

### 2. Optional: Sync & Reconcile Gmail Alerts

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
python status.py --json
```

### 4. Launch the Local Dashboard

- **Windows:** Double-click `frontend\Start.cmd` (or run `py -3 -I -B frontend\localhost.py`).
- **Linux:** Run `python3 -I -B frontend/localhost.py`.

Open the `http://127.0.0.1:<port>/` address printed in the terminal. Until `frontend/localhost.py` is updated to serve the SQLite API contract in `API.md`, the UI automatically falls back to `frontend/dist/vault.js` (legacy encrypted blob mode).

## Security & Privacy Notes

- Never commit `secrets/`, `data/`, `demo_data/`, `digests/`, `*.db`, `*.db-journal`, `*.db-wal`, `*.db-shm`, `*.csv`, `*.vault`, `*.hc`, or `.env`. *(Before storing vaults or VeraCrypt containers in the repo folder, confirm `*.vault`, `*.hc`, `*.db-wal`, and `*.db-shm` are added to `.gitignore`, and narrow the unanchored `dist/` rule to `/dist/` so new files under `frontend/dist/` are not ignored.)*
- **At-rest encryption vs. login screen:** Use a **VeraCrypt encrypted file container** (single `.hc` file, e.g., 50–250 MB, formatted `exFAT` — no spare drive or partition needed) pointed to by `FINANCE_DATA_DIR` to encrypt `finance.db`, CSV exports, and future digests on disk. The dashboard password screen (`secrets/dashboard_auth.json`) only gates browser access while the container is mounted.
- Incoming emails are treated as untrusted input: HTML is parsed with `html.parser` (ignoring `<script>` and `<style>` blocks), sender authentication is checked via `Authentication-Results`, and monetary amounts are cross-checked between headline and table fields where both appear.

## Roadmap

### Phase 1 — MVP & Local Dashboard v1
- [x] Git repo, `.gitignore`, and GPLv3 license
- [x] Gmail `Banking` filter and read-only OAuth setup (Chase)
- [x] SQLite schema, migrations, and dashboard tables (`db.py`)
- [x] Idempotent Chase checking/savings CSV importer (`import_chase_csv.py`)
- [x] Gmail alert parsing, rate-limit backoff, and CSV reconciliation (`ingest_gmail.py`)
- [x] Read-only CLI status snapshot with `--json` and `data_version` (`status.py`)
- [x] Synthetic demo database generator (`seed_demo.py`)
- [x] Local API contract (`API.md`) and SQLite-ready frontend UI (`frontend/dist/app.js`, incl. Debt, Retirement, and Gmail views)
- [ ] Merge multi-bank CSV dispatcher PR (`csv_import.py` + refactored `import_chase_csv.py` for Chase & Deseret First)
- [ ] Wire `frontend/localhost.py` to `finance.db`, auth lock routes, `GET /api/status`, `GET /api/snapshot`, CRUD routes, and `POST /api/import-csv`
- [ ] Build `migrate_vault.py` (`COVE01` direct decryption via `cryptography`)
- [ ] Update `.gitignore` (`*.vault`, `*.hc`, `*.db-wal`, `*.db-shm`, `/dist/`) and document VeraCrypt `.hc` setup
- [ ] Seed real `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`
- [ ] Add transaction categorization rules (`categorize.py`)
- [ ] Build deterministic analytics module (`analytics/`) generating scrubbed JSON summaries (including Form 1099-C awareness tracking and settlement draft safety checks)
- [ ] Select a local Ollama model (3B–4B `Q4_K_M`, `num_ctx=4096`) and generate `digests/YYYY-MM-DD.md`
- [ ] Automate runs via Windows Task Scheduler (and `cron` / `systemd` timer on Linux)
- [ ] Move `data/` (and optionally `OLLAMA_MODELS`) into a VeraCrypt `exFAT` `.hc` container via `FINANCE_DATA_DIR`

### Phase 2 — Expansion
- [ ] Local email or offline `.eml` digest delivery
- [ ] Broader Gmail scope for subscriptions, renewals, price hikes, and itemized receipts (and optional Deseret First alert parsing if enabled)
- [ ] Optional interactive Q&A over verified SQLite queries inside the local dashboard

## Local API

See [API.md](API.md) for the complete `127.0.0.1`-only HTTP API contract served by `frontend/localhost.py` (`X-Session-Token` + `Host`/`Origin`/`Sec-Fetch-Site` enforcement).

- **Auth & Lock:** `GET /api/auth`, `POST /api/auth/setup`, `POST /api/auth/unlock`, `POST /api/auth/lock` (900s idle timeout; passive checks do not reset activity).
- **Reads & Polling:** `GET /api/status` (includes `data_version`, polled every 30s) and `GET /api/snapshot` (supports `?reason=poll`; returns accounts, transactions with `status`/`source`, budgets, bills, goals, `debts`, `settlement_program`, `retirement`, and `dismissed`).
- **Writes & Import:** CRUD on `/api/accounts`, `/api/tx`, `/api/budgets`, `/api/bills`, `/api/goals`, `POST`/`DELETE` on `/api/dismissed`, and `POST /api/import-csv` (auto-detects Chase & Deseret First once the CSV PR merges).
- **Conventions:** Exact integer cents, basis points (`*_bps`), negative outflows / positive inflows, ISO dates, and string IDs.

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
