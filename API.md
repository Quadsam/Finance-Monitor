# Local HTTP API Contract (`API.md`)

Specification for the `127.0.0.1`-only HTTP API served by `frontend/localhost.py` and consumed by `frontend/dist/app.js`.

- **Status:** Draft contract — transitioning `frontend/localhost.py` from `finance.vault` blob endpoints to direct SQLite (`finance.db`) endpoints.
- **Single source of truth:** `finance.db` (located under `config.DATA_DIR` / `FINANCE_DATA_DIR`). CLI scripts (`import_chase_csv.py`, `ingest_gmail.py`, `status.py`) and the local web server operate on the same SQLite database.
- **Tracked frontend files:** `frontend/dist/` holds hand-written source files (`app.js`, `style.css`, and fonts), not build output, and remains tracked in Git.

---

## 1. Launcher, Security & Transport

### Process & Binding
- Binds strictly to `127.0.0.1` on an ephemeral port (`0`), single-user local process.
- Launched via `frontend/Start.cmd` (`py -3 -I -B localhost.py` / `python -I -B localhost.py` on Windows; `python3 -I -B localhost.py` on Linux). Because `-I` strips the script directory and ignores `PYTHONPATH`, `localhost.py` explicitly inserts the repository root (`ROOT.parent`) onto `sys.path` before importing `config`, `db`, `status`, or `import_chase_csv`.
- Route matching uses `urllib.parse.urlparse(self.path).path` so query parameters do not break routing.
- `server.lock` lives inside `config.DATA_DIR` (instead of `frontend/data/`) so `FINANCE_DATA_DIR` covers both CLI tools and the dashboard server.

### Required Request Headers (all `/api/*` routes)
| Header | Requirement |
| --- | --- |
| `Host` | Must equal `127.0.0.1:<port>`. |
| `Sec-Fetch-Site` | Must equal `same-origin`. |
| `X-Session-Token` | Per-process random hex token injected into `<meta name="session" content="...">` in `Open.html`; compared with `secrets.compare_digest`. |
| `Origin` | Must equal `http://127.0.0.1:<port>` on all state-changing methods (`POST`, `PATCH`, `DELETE`). |
| `Content-Type` | `application/json` on requests with a JSON body. |

Static asset routes (`GET /`, `/dist/app.js`, `/dist/style.css`, `/dist/400Regular.ttf`, `/dist/700Bold.ttf`) check `Host` only and retain the existing strict response headers (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`, and strict `Content-Security-Policy` with `connect-src 'self'`).

### Encryption vs. Dashboard Lock Boundary
- **At-rest encryption:** Handled outside Python by a **VeraCrypt encrypted file container** (single `.hc` file, formatted `exFAT` for Windows/Linux portability) mounted and referenced via `FINANCE_DATA_DIR`. This encrypts `finance.db`, imported CSVs, and future digests together while keeping standard `sqlite3` tooling intact. Developing against `seed_demo.py` does not require VeraCrypt.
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
| `400 Bad Request` | Malformed JSON, missing required field, invalid format, or disallowed edit (e.g., changing `a` on an imported row). |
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
- **Percentages / rates:** Integer basis points (`*_bps`, e.g., `1500` = `15.00%`).
- **Dates & timestamps:**
  - Transaction dates, bill due dates, `csv_import` / `email_eod` balance snapshots, and `retirement_snapshots.as_of_date`: ISO `YYYY-MM-DD`.
  - Intraday available-balance alerts (`email_available`) and email metadata (`received_at`, `generated_at`): ISO 8601 with timezone offset (e.g., `2026-12-29T08:03:00-05:00`, `2026-12-30T05:31:42+00:00`).
- **IDs:** Serialized as JSON strings (`"1"`, `"42"`) even though SQLite uses integer primary keys, preserving strict `===`, `<select>`, and `data-do` matching in `app.js`.

### Category Mapping (SQLite <-> UI)
`app.js` computes total spending across all non-`Transfer` outflows, while the donut chart groups only across `categories`. Add **`Debt Settlement`** and **`Uncategorized`** (plus two hex colors) to `categories` and `colors` in `app.js` so donut slices match the center total.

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

> **Frontend compatibility note:** `app.js` currently uses truthiness checks (`if (x.source)`) to detect imported CSV rows (locking account changes and treating transfers as single-sided). Because `"manual"` is truthy in JavaScript, update those guards to `x.source === 'csv_import'` (or `x.source && x.source !== 'manual'`) when adopting `source`.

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
Lightweight health, ingestion summary, and change-detection endpoint. Shares the same `build_status_report(conn)` helper as `python status.py --json`.

#### `data_version` & Polling
- `data_version` is a short SHA-256 hex digest derived from DB file metadata (`st_mtime_ns`, `st_size`) and cheap table aggregates (row counts, `MAX(id)`, `SUM(amount_cents)`, `MAX(processed_at)`). It intentionally avoids SQLite `PRAGMA data_version`, which does not detect changes cleanly across fresh `?mode=ro` connections.
- **Recommended frontend polling:** Call `GET /api/status` every 15–30 seconds only when `!document.hidden`, `!busy`, and `!dialog.open`. If `data_version` differs from the last loaded snapshot, fetch `GET /api/snapshot?reason=poll`, recompute recurring suggestions, and preserve `#search` focus / active state. On `401`, return to the lock screen.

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
    "savings_goals_count": 1,
    "retirement_snapshots_count": 1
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
    { "id": "1", "status": "enrolled", "original_enrolled_cents": 450000 }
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
      "balance_cents": 185000,
      "contribution_bps": 600,
      "as_of_date": "2026-12-30"
    }
  ],
  "dismissed": ["coffeeclub"]
}
```

#### Field Notes
- **`accounts.opening`:** SQLite does not store a static opening-balance column. The adapter synthesizes `opening = latest_posted_balance_cents - SUM(posted tx through snapshot as_of)` (preferring `csv_import`, falling back to `manual`) so `app.js`'s running `amt(a, date)` aligns with the bank balance history.
- **`accounts.through`:** Latest `posting_date` of `csv_import` rows for that account, or `null` if none exist.
- **`tx.to`:** Present only on paired `manual` transfers; omitted on single-sided `csv_import` / `gmail_alert` rows.
- **`debts`:** Projects `enrolled_debts` rows (exact additional columns follow `db.py` schema).
- **`bills.cycle`:** One of `"Weekly"`, `"Biweekly"`, `"Monthly"`, `"Quarterly"`, `"Yearly"`.

---

## 5. Write Endpoints (require unlocked session)

All writes run under the server write lock (`LOCK`) and return the created/updated resource (or deletion confirmation) alongside the refreshed `data_version`.

### Accounts
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/accounts` | `{ "name": "Chase Checking", "opening": 100000, "account_type": "checking" }` (`account_type` optional, default `"checking"`) | `201` `{ "id", "name", "account_type", "opening", "through": null, "data_version" }` (`409` on duplicate name, case-insensitive) |
| `PATCH /api/accounts/:id` | Subset of `{ "name", "opening", "account_type" }` (`opening` updates the baseline `manual` adjustment so current posted balance matches) | `200` updated account + `data_version` |
| `DELETE /api/accounts/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` (`409` if referenced by transactions) |

### Transactions
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/tx` | `{ "a": "1", "name": "Rent", "amount": -120000, "date": "2026-12-01", "cat": "Housing", "status": "posted", "to": "2", "notes": null }` (`status`, `to`, `notes` optional; `source` forced to `"manual"`; `to` required only for manual transfers) | `201` created `tx` object + `data_version` |
| `PATCH /api/tx/:id` | Subset of `{ "name", "amount", "date", "cat", "a", "to", "notes", "status" }` (rejects `a` changes on `csv_import` / `gmail_alert` rows with `400`; keeps `import_hash` immutable) | `200` updated `tx` object + `data_version` |
| `DELETE /api/tx/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }`. If deleting a `gmail_alert` row, also unlinks `processed_emails.linked_transaction_id` and marks that email `ignored` so future syncs do not recreate the placeholder. |

### Budgets
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/budgets` | `{ "name": "Groceries", "target": 40000 }` (`target > 0`) | `201` `{ "id", "name", "target", "data_version" }` (`409` on duplicate category) |
| `PATCH /api/budgets/:id` | Subset of `{ "name", "target" }` | `200` `{ "id", "name", "target", "data_version" }` |
| `DELETE /api/budgets/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Recurring Bills
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/bills` | `{ "name": "Internet", "amount": 6000, "due": "2027-01-05", "cycle": "Monthly", "detected": "internet" }` (`detected` optional) | `201` bill object + `data_version` (`409` on duplicate normalized merchant) |
| `PATCH /api/bills/:id` | Subset of `{ "name", "amount", "due", "cycle", "detected" }` | `200` bill object + `data_version` |
| `DELETE /api/bills/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Savings Goals
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/goals` | `{ "name": "Emergency Fund", "target": 100000, "amount": 25000 }` (`target > 0`, `amount >= 0`) | `201` goal object + `data_version` |
| `PATCH /api/goals/:id` | Subset of `{ "name", "target", "amount" }` | `200` goal object + `data_version` |
| `DELETE /api/goals/:id` | *(none)* | `200` `{ "deleted": true, "id", "data_version" }` |

### Dismissed Recurring Suggestions
| Method & Path | Request Body | Response |
| --- | --- | --- |
| `POST /api/dismissed` | `{ "detected": "coffeeclub" }` (idempotent `INSERT OR IGNORE`) | `201` (or `200` if already present) `{ "detected", "data_version" }` |
| `DELETE /api/dismissed/:detected` | *(none)* | `200` `{ "deleted": true, "detected", "data_version" }` |

---

## 6. CSV Import Endpoint (`POST /api/import-csv`)

Runs the canonical `import_chase_csv.py` logic directly so `import_hash`, pending rows (including future posting dates), stale-pending cleanup, internal transfer detection, and daily balance snapshots behave identically across CLI and UI.

- **Max size:** `csv_text` must be `<= 5,000,000` UTF-8 bytes (larger payloads return `413`).
- **Privacy:** `csv_text` is written to a temporary file inside the server lock, processed, and deleted in a `finally` block (not persisted to `data/imports/`).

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
  "inserted": 4,
  "skipped": 28,
  "stale_pending_cleared": 1,
  "snapshots_recorded": 1,
  "data_version": "c71e8b402a91f004"
}
```

After a successful import, the frontend displays the counts in a toast/notice and calls `GET /api/snapshot` to refresh the ledger.

---

## 7. Backend Schema Additions & Local Tooling

- **New SQLite tables in `db.py`:**
  - `budgets` (`id`, `category`, `target_cents`)
  - `recurring_bills` (`id`, `name`, `amount_cents`, `due_date`, `cycle`, `detected_key`)
  - `dismissed_recurring` (`detected_key` primary key, `dismissed_at`)
  - Manual paired transfers: optional `to_account_id` column on `transactions` (nullable foreign key to `accounts.id`) so `POST /api/tx` maps cleanly to `tx.to` without creating unlinked duplicate rows.
- **Demo database (`seed_demo.py`):** Run `FINANCE_DATA_DIR=./demo_data python seed_demo.py` to generate synthetic accounts, transactions (posted/pending/placeholders), balance snapshots, ignored-email summaries, and sample non-Chase tracking rows without exposing real data or Gmail OAuth.
- **Vault migration (`migrate_vault.py`):** One-off local script to move existing `COVE01` data (`6`-byte magic + `16`-byte salt + `12`-byte IV + AES-256-GCM ciphertext, PBKDF2-HMAC-SHA256 at `600,000` iterations) into `finance.db` with deduplication against existing CSV rows.
- **CLI diagnostics:** `python status.py --json` outputs the same report shape as `GET /api/status` (omitting HTTP auth).

---

## 8. Open Decisions to Confirm

1. **`amt()` and `detect()` with `pending` / `gmail_alert` rows:** Confirm whether `amt()` should exclude `gmail_alert` placeholders (and/or `pending` CSV rows) so posted balances match Chase, and guard `detect()` against double-counting an unlinked email alert alongside a matching pending row.
2. **`migrate_vault.py` decryption path:** Choose between direct `COVE01` decryption in Python (requires the `cryptography` package) or a temporary decrypted JSON export from the old frontend (pure stdlib).
3. **Manual transfer editing:** Confirm whether `POST /api/tx` transfers remain single-row records using `to_account_id` (closest match to `app.js`) rather than two mirrored ledger rows.
