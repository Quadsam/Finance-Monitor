# Personal Finance & Email Monitor AI — Project Outline

## 1. Goal & Non-Goals
- **Goal:** Build a locally hosted, cross-OS (Windows ↔ Linux) Python assistant that monitors Chase checking/savings activity and `Finance`-labeled Gmail messages, tracks debt-settlement progress + emergency fund/goals + 401(k) snapshots accurately, and delivers actionable suggestions to spend less and grow finances.
- **Non-Goals (Phase 1 / MVP):**
  - No bank write access, transfers, or automated investing.
  - No sending, editing, or deleting Gmail messages (`gmail.readonly` only).
  - No regulated investment or tax advice (cash-flow, fee, and goal math + 1099-C awareness flags only).

## 2. Data Sources & Scope
- **Gmail Ingestion (Phase 1):** Direct Gmail API (skip Outlook) using `gmail.readonly`, restricted strictly to `label:Finance` for Chase transaction alerts and occasional EOD balance emails.
  - Publish personal OAuth consent screen to *In production* to avoid the 7-day Testing refresh-token expiry.
- **Chase CSV Ground Truth (Phase 1):** Periodic manual CSV exports for Chase **checking and savings** only:
  - Expected columns: `Details, Posting Date, Description, Amount, Type, Balance, Check or Slip #`
  - Posted transactions anchor the ledger; `Balance` column updates `balance_snapshots` automatically.
  - Tag internal checking ↔ savings moves as `internal_transfer` (excluded from spending/income totals).
- **Reconciliation:** Match instant Gmail alerts against posted CSV rows (amount, merchant similarity, date window) and track `message_id` + transaction hashes for idempotent re-runs.
- **Phase 2 Expansion:** Broader Gmail scope for subscriptions, renewals, price hikes, and itemized receipts; optional direct bank API later.

## 3. Storage & Cross-OS Encryption
- **Code Repository:** Python code in Git (`.gitignore` excludes `*.db`, `*.csv`, `*.env`, OAuth tokens). Separate OS-specific `venv`s built from `requirements.txt`.
- **Separate Encrypted Data Drive:** VeraCrypt partition/container formatted as **exFAT** so Windows and Linux share the same `data/` folder seamlessly without leaving files behind during OS switches.
  - Holds `finance.db`, imported CSVs, `digests/*.md`, and optionally `OLLAMA_MODELS`.
  - Cleanly close SQLite connections (default rollback journal mode) and unmount before rebooting.
- **Secrets:** Stored per OS via `keyring` (Windows Credential Manager / Linux Secret Service) or gitignored `.env`.

## 4. Architecture & Database Schema
1. **Ingestion (`ingest/`):** Gmail API fetcher + Chase CSV importer; strips HTML and treats email bodies as untrusted text.
2. **SQLite Ledger (`data/finance.db`, integer cents everywhere):**
   - `accounts`, `transactions`, `balance_snapshots`, `processed_emails`
   - `settlement_program` (escrow balance, monthly draft, draft day, fee %, monthly account fee)
   - `enrolled_debts` (original balance, reported balance, status, settled amount, fee charged, settled date, forgiven amount for 1099-C tracking)
   - `savings_goals` (emergency fund + personal goals)
   - `retirement_snapshots` (401(k) contribution %, employer match cap, balance snapshots)
3. **Deterministic Analytics (`analytics/`):** Spending deltas, burn rate, checking-balance draft safety check, all-in settlement savings (`settled + fees` vs. `enrolled`), 1099-C exposure flags, emergency-fund runway, and 401(k) contribution room.
4. **Local AI Advisor (`advisor/`):** Calls local Ollama endpoint (`num_ctx=4096`) with sanitized, aggregated JSON only (account/card numbers scrubbed) to produce plain-English takeaways.

## 5. Hardware & Local LLM Profile
- **Hardware:** GTX 1650 Super (4 GB VRAM) + 24 GB RAM
- **Primary Target Models (`Q4_K_M`):** `llama3.2:3b` (fastest baseline), `granite4.2:3b` (JSON-friendly, low KV cache), `phi4-mini` (strong small reasoning at 4K ctx), `qwen3:4b` (strong all-rounder, tight VRAM fit).
- **Optional Slow Batch Model:** `qwen3:8b` (CPU/RAM offload acceptable for unattended scheduled digests).

## 6. Two-Phase Roadmap
### Phase 1 — MVP
- [ ] Create VeraCrypt encrypted data drive + Git repo + `.gitignore`
- [ ] Set up Gmail `Finance` filter/label + Google Cloud OAuth (`gmail.readonly`)
- [ ] Build SQLite schema + Chase checking/savings CSV importer + deduplication
- [ ] Add Gmail alert parser for instant transactions & occasional EOD balances
- [ ] Populate `settlement_program`, `enrolled_debts`, `savings_goals`, and `retirement_snapshots`
- [ ] Wire local Ollama (`3B–4B` model) to generate `digests/YYYY-MM-DD.md`

### Phase 2 — Expansion
- [ ] Add local digest email delivery (separate send-only credential or offline `.eml` output)
- [ ] Broaden email scope for subscriptions, free trials, price hikes, and itemized receipts
- [ ] Optional interactive Q&A over verified SQLite queries or `127.0.0.1`-only web dashboard

## 7. Scheduling
- **Windows:** Task Scheduler | **Linux:** `cron` or `systemd` timer
- Track `last_processed_timestamp` / `historyId` so runs catch up cleanly after sleep or OS switches.
