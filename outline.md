# Personal Finance & Email Monitor AI — Project Outline

## 1. Goal & Non-Goals
- **Goal:** Build a locally hosted, cross-OS (Windows ↔ Linux) personal finance system with a SQLite single-source-of-truth ledger, multi-bank CSV imports, optional Gmail alert ingestion, a `127.0.0.1`-only web dashboard, and a future local AI advisor that tracks debt-settlement progress, emergency fund/goals, and 401(k) snapshots using exact integer-cent math.
- **Non-Goals (Phase 1 / MVP):**
  - No bank write access, transfers, or automated investing.
  - No sending, editing, or deleting Gmail messages (`gmail.readonly` only).
  - No regulated investment or tax advice (cash-flow, fee, and goal math + 1099-C awareness flags only).

## 2. Data Sources & Scope
- **CSV Ground Truth (Phase 1):** Periodic manual CSV exports (multi-user / multi-bank):
  - **Chase** checking & savings (`import_chase_csv.py`): `Details, Posting Date, Description, Amount, Type, Balance, Check or Slip #`. Blank `Balance` marks pending rows; posted rows update `balance_snapshots` automatically; internal checking ↔ savings moves are flagged `is_internal_transfer = 1`.
  - **Deseret First** checking & savings (`csv_import.py`, pending PR): 14-column export with 5-decimal amounts parsed strictly via `Decimal`, `Transaction ID`-based deduplication (ignoring shared `Reference Number`), conservative `Transaction Category` mapping, and in-place pending → posted promotion.
- **Optional Gmail Ingestion (Phase 1, Chase only):** Direct Gmail API using `gmail.readonly`, restricted strictly to `label:Banking` (`Finance` is reserved in Gmail) for Chase alerts (`no.reply.alerts@chase.com`) — transaction alerts, EOD summaries, intraday available-balance / Overdraft Assist alerts, and informational notices logged as `ignored`.
  - Not required for CSV-only setups (e.g., Deseret First without email alerts); dashboard and ledger work fully with zero emails ingested.
  - Publish personal OAuth consent screen to *In production* to avoid the 7-day Testing refresh-token expiry (`ingest_gmail.py` handles `RefreshError` interactively in the meantime).
- **Reconciliation:** Match instant Gmail alerts against posted CSV rows (amount, merchant similarity, date window), defer when a matching pending CSV row exists, and track `message_id` + `import_hash` for idempotent re-runs.
- **Phase 2 Expansion:** Broader Gmail scope for subscriptions, renewals, price hikes, and itemized receipts; optional Deseret First email alert parsing if enabled later.

## 3. Storage & Cross-OS Encryption
- **Code Repository:** Python backend and hand-written `frontend/dist/` assets tracked in Git (`.gitignore` excludes `data/`, `demo_data/`, `digests/`, `secrets/`, `*.db`, `*.csv`, `.env`; add `*.vault`, `*.hc`, `*.db-wal`, `*.db-shm`, and narrow `dist/` to `/dist/`). Separate OS-specific `venv`s.
- **Encrypted File Container (`FINANCE_DATA_DIR`):** A single **VeraCrypt file container** (`.hc`, e.g., 50–250 MB — no spare drive or dedicated partition needed) formatted as **exFAT** so Windows and Linux share the same `data/` folder cleanly.
  - Holds `finance.db`, imported CSVs, and future `digests/*.md` (and optionally `OLLAMA_MODELS` on a larger container if desired).
  - Cleanly close SQLite connections (`PRAGMA journal_mode = DELETE`) and unmount before rebooting/switching OSes.
  - Demo development uses `FINANCE_DATA_DIR=./demo_data` via `seed_demo.py` with no VeraCrypt required.
- **Secrets & Dashboard Access Boundary:** OAuth files, local account/tag maps (`accounts.json`, `tags.json`), and `dashboard_auth.json` (salted `scrypt`/`pbkdf2_hmac` hash) live in gitignored `secrets/`. The web dashboard login screen gates UI access while mounted; VeraCrypt handles encryption at rest on disk.

## 4. Architecture & Database Schema
1. **Ingestion & Tooling (repo root):**
   - `config.py` — `DATA_DIR` / `FINANCE_DATA_DIR`, `DB_PATH`, `SECRETS_DIR`, `GMAIL_LABEL = "Banking"`, sender, and future Ollama settings.
   - `import_chase_csv.py` (Chase) + pending `csv_import.py` (Chase & Deseret First auto-detect dispatcher).
   - `ingest_gmail.py` (optional Chase Gmail API fetcher; HTML parsed with `html.parser`, emails treated as untrusted text).
   - `status.py` (read-only `?mode=ro` CLI report + `--json` / `data_version` builder).
   - `seed_demo.py` (synthetic ~12-month demo DB generator).
   - `migrate_vault.py` (planned one-off `COVE01` direct decryption via `cryptography`).
2. **SQLite Ledger (`data/finance.db`, 11 tables, integer cents everywhere):**
   - Core ledger: `accounts`, `transactions` (incl. `to_account_id` for single-row manual transfers), `balance_snapshots`, `processed_emails`
   - Dashboard planning: `budgets`, `recurring_bills`, `dismissed_recurring`
   - Non-Chase tracking: `settlement_program` (escrow, monthly draft, draft day, fees), `enrolled_debts` (enrolled/reported balances, status, settlement, fees, forgiven amount for 1099-C awareness), `savings_goals` (emergency fund + goals), `retirement_snapshots` (401(k) balance, contribution %, match cap)
3. **Local Web Dashboard (`frontend/` + `API.md`):**
   - `frontend/localhost.py` (Python stdlib `127.0.0.1` server, `X-Session-Token` + strict CSP; transitioning from `finance.vault` blob routes to `finance.db` + auth lock routes).
   - `frontend/dist/app.js` (SQLite-ready UI with Overview, Accounts, Transactions, Budgets, Recurring, Goals, Debt, Retirement, Gmail activity, and 30s `data_version` polling; legacy `vault.js` fallback kept temporarily).
4. **Deterministic Analytics (`analytics/`, planned):** Spending deltas, burn rate, checking-balance draft safety check, all-in settlement savings (`settled + fees` vs. `enrolled`), 1099-C exposure flags, emergency-fund runway, and 401(k) contribution room.
5. **Local AI Advisor (`advisor/`, planned):** Calls local Ollama endpoint (`num_ctx=4096`) with sanitized, aggregated JSON only (account/card numbers scrubbed) to produce plain-English takeaways (`digests/YYYY-MM-DD.md`).

## 5. Hardware & Local LLM Profile
- **Hardware:** GTX 1650 Super (4 GB VRAM) + 24 GB RAM
- **Primary Target Models (`Q4_K_M`):** `llama3.2:3b` (fastest baseline), `granite4.2:3b` (JSON-friendly, low KV cache), `phi4-mini` (strong small reasoning at 4K ctx), `qwen3:4b` (strong all-rounder, tight VRAM fit).
- **Optional Slow Batch Model:** `qwen3:8b` (CPU/RAM offload acceptable for unattended scheduled digests).

## 6. Two-Phase Roadmap
### Phase 1 — MVP & Local Dashboard v1
- [x] Git repo, `.gitignore`, and GPLv3 license
- [x] Gmail `Banking` filter/label + Google Cloud OAuth (`gmail.readonly`, Chase)
- [x] SQLite schema (11 tables, `to_account_id`) + Chase checking/savings CSV importer + deduplication
- [x] Gmail alert parser for instant transactions, EOD summaries, & available-balance alerts + reconciliation
- [x] Read-only status snapshot (`status.py --json` + `data_version`) & synthetic demo seeder (`seed_demo.py`)
- [x] `API.md` contract & SQLite-ready frontend UI (`frontend/dist/app.js` with Debt, Retirement, and Gmail views)
- [ ] Merge multi-bank CSV dispatcher PR (`csv_import.py` + refactored `import_chase_csv.py`)
- [ ] Rewrite `frontend/localhost.py` for SQLite API, dashboard auth lock, and `POST /api/import-csv`
- [ ] Write `migrate_vault.py` (direct `COVE01` decryption via `cryptography`)
- [ ] Create VeraCrypt `.hc` (`exFAT`) file container + update `.gitignore` (`*.vault`, `*.hc`, `*.db-wal`, `*.db-shm`, `/dist/`)
- [ ] Populate real `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`
- [ ] Add categorization rules (`categorize.py`) & deterministic analytics (`analytics/`)
- [ ] Wire local Ollama (`3B–4B` model) to generate `digests/YYYY-MM-DD.md`
- [ ] Set up scheduled runs (Task Scheduler / `cron` / `systemd` timer)

### Phase 2 — Expansion
- [ ] Add local digest email delivery (separate send-only credential or offline `.eml` output)
- [ ] Broaden email scope for subscriptions, free trials, price hikes, and itemized receipts (and optional Deseret First alert parsing)
- [ ] Optional interactive Q&A over verified SQLite queries inside the dashboard

## 7. Scheduling
- **Windows:** Task Scheduler | **Linux:** `cron` or `systemd` timer
- Track `last_processed_timestamp` / `historyId` (alongside `processed_emails`) so runs catch up cleanly after sleep or OS switches.
