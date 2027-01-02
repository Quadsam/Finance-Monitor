# Local HTTP API Contract (`API.md`)

Specification for the `127.0.0.1`-only HTTP API served by `frontend/localhost.py` and consumed by `frontend/dist/app.js`.

- **Status:** Frontend contract implemented on `main` (`frontend/dist/app.js` with legacy `vault.js` fallback). Backend SQLite schema (`db.py`), status builder (`status.py --json`), and demo seeder (`seed_demo.py`) are on `main`; the multi-bank CSV dispatcher (`import_chase_csv.py` refactor + `csv_import.py`) is pending PR review; wiring `frontend/localhost.py` to `finance.db` is the next implementation step.
- **Single source of truth:** `finance.db` (located under `config.DATA_DIR` / `FINANCE_DATA_DIR`). CLI scripts (`import_chase_csv.py`, pending `csv_import.py`, `ingest_gmail.py`, `status.py`) and the local web server operate on the same SQLite database.
- **Tracked frontend files:** `frontend/dist/` holds hand-written source files (`app.js`, `vault.js`, `style.css`, and fonts), not build output, and remains tracked in Git.

---

## 1. Launcher, Security & Transport

### Process & Binding
- Binds strictly to `127.0.0.1` on an ephemeral port (`0`), single-user local process.
- Launched via `frontend/Start.cmd` (`py -3 -I -B localhost.py` / `python -I -B localhost.py` on Windows; `python3 -I -B localhost.py` on Linux). Because `-I` strips the script directory and ignores `PYTHONPATH`, `localhost.py` must insert the repository root (`ROOT.parent`) onto `sys.path` before importing `config`, `db`, `status`, or `csv_import`.
- Route matching uses `urllib.parse.urlparse(self.path).path` so query parameters (e.g., `?reason=poll`) do not break routing.
- `server.lock` moves into `config.DATA_DIR` (instead of `frontend/data/`) so `FINANCE_DATA_DIR` covers both CLI tools and the dashboard server.

### Required Request Headers (all `/api/*` routes)
| Header | Requirement |
| --- | --- |
| `Host` | Must equal `127.0.0.1:<port>`. |
| `Sec-Fetch-Site` | Must equal `same-origin`. |
| `X-Session-Token` | Per-process random hex token injected into `<meta name="session" content="...">` in `Open.html`; compared with `secrets.compare_digest`. |
| `Origin` | Must equal `http://127.0.0.1:<port>` on all state-changing methods (`POST`, `PATCH`, `DELETE`). |
| `Content-Type` | `application/json` on requests with a JSON body. |

Static asset routes (`GET /`, `/dist/app.js`, `/dist/vault.js`, `/dist/style.css`, `/dist/400Regular.ttf`, `/dist/700Bold.ttf`) check `Host` only and retain the existing strict response headers (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`, and strict `Content-Security-Policy` with `connect-src 'self'`).

- **Legacy server fallback:** When `GET /api/auth` returns `404`, `frontend/dist/app.js` probes `GET /api/status` for `{ "exists": boolean }` and dynamically loads `/dist/vault.js` to stay compatible with the pre-SQLite `finance.vault` server until retired.

### Encryption vs. Dashboard Lock Boundary
- **At-rest encryption:** Handled outside Python by a **VeraCrypt encrypted file container** (single `.hc` file, e.g., 50–250 MB, formatted `exFAT` for Windows/Linux portability — no spare drive or dedicated partition required) mounted and referenced via `FINANCE_DATA_DIR`. This encrypts `finance.db`, imported CSVs, and future digests together while keeping standard `sqlite3` tooling intact. Developing against `seed_demo.py` does not require VeraCrypt.
- **Dashboard login screen:** `localhost.py` stores a salted password hash (`hashlib.scrypt` or `pbkdf2_hmac`) in `secrets/dashboard_auth.json` (gitignored, never exposed over HTTP). This gates browser access to the UI while the container is mounted; it does **not** encrypt `finance.db` on disk.

### Standard Error Shape & Status Codes
Errors return JSON:

```json
{
  "error": "Human-readable description",
  "code": "validation_error"
}
```

| Status | Meaning |
| --- | --- |
| `200 OK` | Request succeeded (reads, updates, deletes, lock/unlock, CSV import). |
| `201 Created` | Resource created via `POST` (or initial password configured). |
| `400 Bad Request` | Malformed JSON, missing required field, invalid format, unrecognized CSV headers, sub-cent CSV amounts, or disallowed edit (e.g., changing `a` on an imported row). |
| `401 Unauthorized` | Dashboard is locked (any non-`/api/auth*` endpoint) or wrong password on unlock. |
| `403 Forbidden` | Failed `Host`, `Sec-Fetch-Site`, `Origin`, or `X-Session-Token` verification. |
| `404 Not Found` | Unknown endpoint or record ID. |
| `409 Conflict` | Duplicate unique name/category/bill merchant, deleting an account with existing transactions, or calling `/api/auth/setup` when already configured. |
| `413 Content Too Large` | Request body exceeds limit (`256 KB` for standard JSON writes; `5,000,000` bytes for `csv_text` in `/api/import-csv`). |
| `415 Unsupported Media Type` | Missing or incorrect `Content-Type`. |
| `429 Too Many Requests` | Repeated consecutive failed unlock attempts (temporary backoff). |
| `500 Internal Server Error` | Unexpected SQLite or filesystem error. |

---

## 2. Shared Data Conventions

- **Money:** Exact integer cents everywhere.
  - Transactions: negative = outflow (`-14915` = `-$149.15`), positive = inflow (`25000` = `+$250.00`).
  - `budgets.target`, `bills.amount`, `goals.target`, and `goals.amount`: positive/non-negative magnitudes (`goals.amount` allows `0`).
- **Percentages / rates:** Integer basis points (`*_bps`, e.g., `2500` = `25.00%`).
- **Dates & timestamps:**
  - Transaction dates, bill due dates, `csv_import` / `email_eod` balance snapshots, and `retirement_snapshots.as_of_date`: ISO `YYYY-MM-DD`.
  - Intraday available-balance alerts (`email_available`) and email metadata (`received_at`, `generated_at`): ISO 8601 with timezone offset (e.g., `2026-12-29T08:03:00-05:00`, `2026-12-30T05:31:42+00:00`).
- **IDs:** Serialized as JSON strings (`"1"`, `"42"`) even though SQLite uses integer primary keys, preserving strict `===`, `<select>`, and `data-do` matching in `app.js`.

### Category Mapping (SQLite <-> UI)
`frontend/dist/app.js` includes both **`Debt Settlement`** and **`Uncategorized`** in `categories` and `colors` so donut slices match the center spending total.

| UI `tx.cat` | SQLite (`transactions`) | Notes |
| --- | --- | --- |
| `"Transfer"` | `is_internal_transfer = 1`, `category = NULL` | Excluded from `income()`, `spent()`, and donut slices. |
| `"Income"` | `is_internal_transfer = 0`, `amount_cents > 0`, `category = NULL` | Default for uncategorized non-transfer inflows. |
| `"Uncategorized"` | `is_internal_transfer = 0`, `amount_cents < 0`, `category = NULL` | Default for uncategorized outflows. |
| `"Debt Settlement"` | `category = "debt_settlement"` | Matches `secrets/tags.json` rule format. |
| `"Housing"`, `"Groceries"`, `"Dining"`, `"Transport"`, `"Shopping"`, `"Utilities"`, `"Entertainment"`, `"Health"`, `"Travel"`, `"Other"` | Lowercase equivalent (e.g., `"groceries"`) | Mapped case-insensitively on read and write. |

### Transaction `status` & `source`
Every transaction object includes:
- `status`: `"posted"` | `"pending"`
- `source`: `"csv_import"` | `"gmail_alert"` | `"manual"`

Implemented frontend rules (`frontend/dist/app.js`):
- `isPosted(t)` returns `t.status !== 'pending' && t.source !== 'gmail_alert'`.
- `amt()`, `income()`, `spent()`, and `detect()` exclude pending CSV rows and unmatched `gmail_alert` placeholders so totals match posted bank balances and recurring detection does not double-count charges.
- Both row types still appear in transaction lists with visual badges (`Pending` / `Unmatched Gmail alert`).
- Imported-row guards check `x.source && x.source !== 'manual'` so manual rows are not treated like locked CSV imports.

---

## 3. Authentication & Lock Endpoints

All `/api/auth*` routes still require `Host`, `Sec-Fetch-Site`, `X-Session-Token`, and `Origin` (on `POST`), but are exempt from the `401` lock check.

### Idle Timeout Rule
- Default idle timeout: `900` seconds (15 minutes).
- User-initiated reads/writes (`GET /api/snapshot` without `?reason=poll`, `POST`/`PATCH`/`DELETE` routes, and `POST /api/auth/unlock`) reset the server's `last_activity` timestamp.
- Passive checks (`GET /api/auth`, `GET /api/status`, and `GET /api/snapshot?reason=poll`) **do not** reset `last_activity`.

### `GET /api/auth`
Returns current lock state without leaking database metadata or balances.

```json
{
  "configured": true,
  "unlocked": false,
  "idle_timeout_seconds": 900
}
```

### `POST /api/auth/setup`
Creates the initial dashboard password (`configured` must be `false`; otherwise `409 Conflict`). Password must be at least 12 characters.

Request:
```json
{ "password": "your-long-passphrase" }
```

Response (`201 Created`):
```json
{
  "configured": true,
  "unlocked": true,
  "idle_timeout_seconds": 900
}
```

### `POST /api/auth/unlock`
Verifies password against `secrets/dashboard_auth.json`. Returns `401` on mismatch and `429` after repeated consecutive failures.

Request:
```json
{ "password": "your-long-passphrase" }
```

Response (`200 OK`):
```json
{
  "configured": true,
  "unlocked": true,
  "idle_timeout_seconds": 900
}
```

### `POST /api/auth/lock`
Immediately locks the dashboard session.

Response (`200 OK`):
```json
{
  "configured": true,
  "unlocked": false,
  "idle_timeout_seconds": 900
}
```

---

## 4. Read Endpoints (require unlocked session)

Read endpoints open `finance.db` with `?mode=ro` via direct Python imports (never spawning `status.py` as a subprocess).

### `GET /api/status`
Lightweight health, ingestion summary, and change-detection endpoint. Calls `build_status_report(conn, db_path=DB_PATH)` from `status.py` (shared with `python status.py --json`).

#### `data_version` & Polling
- `data_version` is a 16-character SHA-256 hex digest computed by `status.build_data_version()` from DB file metadata (`st_size`, `st_mtime_ns`, plus `-wal` if present) and cheap table aggregates (row counts, `MAX(id)`, sums, and latest timestamps). It intentionally avoids SQLite `PRAGMA data_version`, which does not reliably detect changes across fresh `?mode=ro` connections.
- **Frontend polling (`app.js`):** Polls `GET /api/status` every **30 seconds** only when `!localVault`, `unlocked`, `!document.hidden`, `!busy`, and `!dialog.open`. When `data_version` changes, it fetches `GET /api/snapshot?reason=poll`, recomputes `suggestions = detect(data.tx)`, updates the Overview `Gmail activity` card, guards against stale responses via a `revision` counter, and restores `#search` focus and selection range. On `401`, it returns to the lock screen.

Response (`200 OK`):
```json
{
  "generated_at": "2026-12-30T20:15:00+00:00",
  "data_version": "9f2a4c71e80b3d12",
  "db": {
    "name": "finance.db",
    "size_bytes": 135168,
    "tables": ["accounts", "balance_snapshots", "budgets", "dismissed_recurring", "enrolled_debts", "processed_emails", "recurring_bills", "retirement_snapshots", "savings_goals", "settlement_program", "transactions"]
  },
  "accounts": [
    {
      "id": "1",
      "name": "Chase Checking",
      "account_type": "checking",
      "tx_count": 142,
      "first_date": "2026-10-01",
      "last_date": "2026-12-30",
      "csv_pending_count": 1,
      "gmail_placeholder_count": 0,
      "internal_transfer_count": 6,
      "latest_balances": {
        "csv_import": { "balance_cents": 84210, "as_of": "2026-12-30" },
        "email_eod": { "balance_cents": 84210, "as_of": "2026-12-29" },
        "email_available": { "balance_cents": 81540, "as_of": "2026-12-30T08:03:00-05:00" }
      }
    }
  ],
  "gmail": {
    "total_processed": 64,
    "latest_received_at": "2026-12-30T05:31:42+00:00",
    "by_kind": {
      "transaction_alert": 22,
      "eod_balance": 20,
      "available_balance": 6,
      "ignored": 16,
      "unparsed": 0
    },
    "awaiting_csv_link": 1,
    "unparsed_count": 0,
    "ignored_reasons": {
      "statement ready notice": 4,
      "credit-report past-due alert": 3,
      "overdraft/declined notice": 2
    }
  },
  "pending": {
    "csv_pending_count": 1,
    "gmail_placeholder_count": 0,
    "aged_placeholders": []
  },
  "uncategorized": {
    "categorized_count": 48,
    "uncategorized_non_transfer_count": 88,
    "uncategorized_inflow_count": 6,
    "top_outflows": [
      { "merchant": "EXAMPLE GROCER", "count": 5, "total_cents": -24850 }
    ]
  },
  "tracking": {
    "settlement_program_count": 1,
    "enrolled_debts_count": 3,
    "savings_goals_count": 2,
    "retirement_snapshots_count": 4
  }
}
```

### `GET /api/snapshot`
Returns the full row-level payload matching `app.js`'s in-memory `data` shape (plus `data_version` and `settlement_program`).

- Optional query parameter: `?reason=poll` (skips resetting the server idle-lock timer).

Response (`200 OK`):
```json
{
  "data_version": "9f2a4c71e80b3d12",
  "accounts": [
    {
      "id": "1",
      "name": "Chase Checking",
      "account_type": "checking",
      "opening": 102500,
      "through": "2026-12-30"
    }
  ],
  "tx": [
    {
      "id": "101",
      "a": "1",
      "name": "AMAZON MKTPL",
      "amount": -14915,
      "date": "2026-12-28",
      "cat": "Shopping",
      "status": "posted",
      "source": "csv_import",
      "notes": null
    },
    {
      "id": "102",
      "a": "1",
      "to": "2",
      "name": "Savings transfer",
      "amount": -5000,
      "date": "2026-12-29",
      "cat": "Transfer",
      "status": "posted",
      "source": "manual",
      "notes": null
    }
  ],
  "budgets": [
    { "id": "1", "name": "Groceries", "target": 40000 }
  ],
  "bills": [
    {
      "id": "1",
      "name": "Streaming Service",
      "amount": 1599,
      "due": "2027-01-15",
      "cycle": "Monthly",
      "detected": "streamingservice"
    }
  ],
  "goals": [
    { "id": "1", "name": "Emergency Fund", "target": 100000, "amount": 25000 }
  ],
  "debts": [
    {
      "id": "1",
      "creditor_name": "Example Card A",
      "original_enrolled_cents": 450000,
      "current_reported_cents": 448500,
      "status": "enrolled",
      "negotiated_settlement_cents": null,
      "program_fee_cents": null,
      "settled_date": null,
      "forgiven_cents": null,
      "notes": null
    }
  ],
  "settlement_program": [
    {
      "id": "1",
      "provider_name": "Example Settlement Co",
      "escrow_balance_cents": 32000,
      "monthly_draft_cents": 16003,
      "draft_day": 17,
      "monthly_account_fee_cents": 995,
      "settlement_fee_bps": 2500
    }
  ],
  "retirement": [
    {
      "id": "1",
      "account_name": "401(k)",
      "as_of_date": "2026-12-30",
      "balance_cents": 185000,
      "contribution_bps": 600,
      "employer_match_cap_bps": 400,
      "notes": null
    }
  ],
  "dismissed": ["coffeeclub"]
}
```

#### Field Notes
- **`accounts.opening`:** SQLite does not store a static opening-balance column. The adapter synthesizes `opening = latest_posted_balance_cents - SUM(posted tx through snapshot as_of)` (preferring `csv_import`, falling back to `manual`) so `app.js`'s running `amt(a, date)` aligns with the bank balance history.
- **`accounts.through`:** Latest `posting_date` of `csv_import` rows for that account, or `null` if none exist.
- **`tx.to`:** Present only on single-row `manual` transfers (`transactions.to_account_id`); omitted on single-sided `csv_import` / `gmail_alert` rows.
- **`settlement_program`:** Always return as an array (even `[]`). `app.js` enables the read-only `Tracking` nav group (`Debt`, `Retirement`) whenever `Array.isArray(data.settlement_program)` is true. `draft_day` and `settlement_fee_bps` are nullable (`app.js` displays `"Not set"`).
- **`debts`:** Projects `enrolled_debts` rows. `debtView()` requires `creditor_name`, `status`, `original_enrolled_cents`, `current_reported_cents`, and `negotiated_settlement_cents`; `program_fee_cents`, `settled_date`, `forgiven_cents`, and `notes` may also be included.
- **`retirement`:** Projects `retirement_snapshots` rows. `retirementView()` reads `account_name`, `as_of_date`, `balance_cents`, `contribution_bps`, and `employer_match_cap_bps`.
- **`bills.cycle`:** One of `"Weekly"`, `"Biweekly"`, `"Monthly"`, `"Quarterly"`, `"Yearly"`.

---

## 5. Write Endpoints (require unlocked session)

All writes run under the server write lock (`LOCK`) and return the created/updated resource (or deletion confirmation) alongside the refreshed `data_version`.

### Accounts
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/accounts` | `{ "name": "Chase Checking", "opening": 100000, "account_type": "checking" }` (`account_type` optional, default `"checking"`) | `201` `{ "id", "name", "account_type", "opening", "through": null, "data_version" }` (`409` on duplicate name, case-insensitive) |
| `PATCH /api/accounts/:id` | Subset of `{ "name", "opening", "account_type" }` (`app.js` omits `opening` when unchanged; when provided, updates the baseline `manual` adjustment so current posted balance matches) | `200` updated account + `data_version` |
| `DELETE /api/accounts/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` (`409` if referenced by `transactions.account_id` or `transactions.to_account_id`) |

### Transactions
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/tx` | `{ "a": "1", "name": "Rent", "amount": -120000, "date": "2026-12-01", "cat": "Housing", "status": "posted", "to": "2", "notes": null }` (`status`, `to`, `notes` optional; `source` forced to `"manual"`; `to` required only for manual transfers) | `201` created `tx` object + `data_version` |
| `PATCH /api/tx/:id` | Subset of `{ "name", "amount", "date", "cat", "a", "to", "notes", "status" }` (preserve omitted columns — `app.js` omits `a` on imported rows and omits `notes`/`status`; `to: null` clears `to_account_id` when converting a manual transfer back to expense/income; reject `a` changes on `csv_import` / `gmail_alert` rows with `400`; keep `import_hash` immutable) | `200` updated `tx` object + `data_version` |
| `DELETE /api/tx/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }`. If deleting a `gmail_alert` row, also unlink `processed_emails.linked_transaction_id = NULL` and set `email_kind = 'ignored'` so `ingest_gmail.py` skips it on future syncs and does not recreate the placeholder. |

*(Note: `app.js` sets the edit-modal date input's `max` to `x.date > today ? x.date : today` so future-dated pending CSV rows remain editable.)*

### Budgets
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/budgets` | `{ "name": "Groceries", "target": 40000 }` (`target > 0`) | `201` `{ "id", "name", "target", "data_version" }` (`409` on duplicate category, case-insensitive) |
| `PATCH /api/budgets/:id` | Subset of `{ "name", "target" }` | `200` `{ "id", "name", "target", "data_version" }` |
| `DELETE /api/budgets/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Recurring Bills
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/bills` | `{ "name": "Internet", "amount": 6000, "due": "2027-01-05", "cycle": "Monthly", "detected": "internet" }` (`detected` optional; derive normalized key if omitted) | `201` bill object + `data_version` (`409` on duplicate `detected_key`) |
| `PATCH /api/bills/:id` | Subset of `{ "name", "amount", "due", "cycle", "detected" }` | `200` bill object + `data_version` |
| `DELETE /api/bills/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Savings Goals
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/goals` | `{ "name": "Emergency Fund", "target": 100000, "amount": 25000 }` (`target > 0`, `amount >= 0`; `app.js` omits `goal_type`, so default `savings_goals.goal_type` to `'goal'`) | `201` goal object + `data_version` |
| `PATCH /api/goals/:id` | Subset of `{ "name", "target", "amount" }` | `200` goal object + `data_version` |
| `DELETE /api/goals/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Dismissed Recurring Suggestions
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/dismissed` | `{ "detected": "coffeeclub" }` (idempotent `INSERT OR IGNORE`) | `201` (or `200` if already present) `{ "detected", "data_version" }` |
| `DELETE /api/dismissed/:detected` | *(none)* | `200` `{ "deleted": true, "detected", "data_version" }` |

---

## 6. CSV Import Endpoint (`POST /api/import-csv`)

Calls `csv_import.import_csv_text()` (pending PR alongside the `import_chase_csv.py` refactor) so header detection, `import_hash`, pending rows (including future posting dates), stale-pending cleanup / in-place promotion, internal transfer detection, and daily balance snapshots behave identically across CLI and UI.

- **Supported bank formats:**
  - **Chase** (`import_chase_csv.py`): 7 required columns, `MM/DD/YYYY` dates, blank `Balance` = pending, existing `import_hash` preserved.
  - **Deseret First** (`csv_import.py`): 14 required columns, 5-decimal monetary strings parsed strictly via `Decimal` (non-zero sub-cent digits rejected with `400`), `import_hash` keyed on `["deseret_first", account_id, transaction_id]` (ignoring non-unique `Reference Number`), conservative `Transaction Category` mapping (`Food & Dining` → `dining`, `Transfers` → `is_internal_transfer = 1`, `Deposits` / `Interest Income` → `NULL`), and in-place pending → posted promotion when `Transaction ID` is reused.
- **Max size:** `csv_text` must be `<= 5,000,000` UTF-8 bytes (larger payloads return `413`).
- **Privacy & cleanliness:** `csv_text` is written to a temporary file inside the server lock, processed with a sanitized basename for `balance_snapshots.source_ref`, and deleted in a `finally` block (not persisted to `data/imports/`). Redirect `init_db()`'s stdout line while calling from the server to keep console output clean.

Request (`Content-Type: application/json`):
```json
{
  "account_id": "1",
  "csv_text": "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n...",
  "filename": "checking.csv"
}
```

Response (`200 OK`):
```json
{
  "account_id": "1",
  "account_name": "Chase Checking",
  "bank": "chase",
  "inserted": 4,
  "skipped": 28,
  "stale_pending_cleared": 1,
  "kept_annotated_pending": 0,
  "snapshots_recorded": 1,
  "data_version": "c71e8b402a91f004"
}
```

After a successful import, `app.js` displays the counts in a toast and calls `GET /api/snapshot` to refresh the ledger.

---

## 7. Backend Schema & Local Tooling

- **Implemented in `db.py` (`main`):**
  - `budgets` (`id`, `category`, `target_cents`, `updated_at`)
  - `recurring_bills` (`id`, `name`, `amount_cents`, `due_date`, `cycle`, `detected_key`, `updated_at`)
  - `dismissed_recurring` (`detected_key` primary key, `dismissed_at`)
  - `transactions.to_account_id` (nullable FK to `accounts(id)` with index `idx_tx_to_account`) for single-row manual transfers.
- **CLI diagnostics (`status.py`, on `main`):** `python status.py --json` outputs the same report shape as `GET /api/status` (omitting HTTP auth), supporting `--db`, `--top`, `--stale-days`, and UTF-8 stdout/stderr on Windows.
- **Demo database (`seed_demo.py`, on `main`):** Run `FINANCE_DATA_DIR=./demo_data python seed_demo.py` (flags: `--db`, `--reset`, `--today`, `--allow-default-db`) to generate synthetic accounts, ~12 months of posted/pending/placeholder transactions, balance snapshots, ignored-email summaries, budgets, recurring bills, dismissed suggestions, and tracking tables without touching real data or Gmail OAuth.
- **Multi-bank CSV dispatcher (`csv_import.py` + `import_chase_csv.py`, pending PR):** Auto-detects Chase vs. Deseret First exports for both CLI (`--account`/`--type`, `--account-id`, `--bank`, `--db`, `--json`) and `POST /api/import-csv`.
- **Vault migration (`migrate_vault.py`, planned):** One-off local script to decrypt `finance.vault` (`COVE01`: 6-byte magic + 16-byte salt + 12-byte IV + AES-256-GCM ciphertext, PBKDF2-HMAC-SHA256 at `600,000` iterations) directly into `finance.db` using Python's `cryptography` package (`getpass` prompt, no plaintext JSON written to disk), mapping UUIDs to SQLite IDs, recording a baseline `manual` snapshot, and deduplicating against existing rows.

---

## 8. Resolved Decisions & Minor Follow-Ups

### Resolved Decisions
1. **Pending & `gmail_alert` rows:** Both are returned in `GET /api/snapshot` with badges, and excluded from `amt()`, `income()`, `spent()`, and `detect()` via `isPosted()` so balances match posted bank balances and charges are not double-counted.
2. **Encryption + dashboard login:** Use a VeraCrypt `.hc` file container (`exFAT`, 50–250 MB) via `FINANCE_DATA_DIR` for at-rest encryption alongside the `localhost.py` password-hash lock screen (`secrets/dashboard_auth.json`, 900s idle timeout) for UI access gating.
3. **`migrate_vault.py` path:** Direct `COVE01` decryption in Python using `cryptography` — no unencrypted intermediate JSON export.
4. **Manual transfers:** Single-row `transactions` records using `to_account_id` (matching `app.js`'s `{ a, to }` model directly).
5. **Auto-refresh polling:** 30-second `GET /api/status` polling with `data_version` and `GET /api/snapshot?reason=poll`.
6. **Non-Chase banks & Gmail alerts:** Gmail ingestion stays optional (Chase-only for now); Deseret First uses CSV import via `csv_import.py`.
7. **Task tracking:** Managed in GitHub Projects on `quadsam/finance-monitor`.

### Minor Follow-Ups (Post-v1 / Polish)
- Verify on real Deseret First exports whether external payments ever arrive labeled `Transfers` in `Transaction Category` (which currently maps to `is_internal_transfer = 1`) and whether Deseret First exports pending rows.
- Optionally hide the `Overview` `Gmail activity` card when `total_processed === 0` for non-Gmail users, and refresh `health` on navigation.
- Review `maxlength="100"` on the transaction edit modal's `name` field for long bank descriptions, and confirm whether `Transactions` `Spending` filter should keep excluding pending/unmatched rows while category filters display them.