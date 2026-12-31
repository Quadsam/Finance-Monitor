# Local HTTP API

This document defines the contract between the Python backend (`localhost.py` reading/writing `data/finance.db`) and the frontend (`frontend/dist/app.js`).

SQLite (`finance.db`) is the **single source of truth**. The browser keeps Dylan's existing in-memory `data` shape for charts, filters, and recurring-bill detection, while persisting edits through targeted API endpoints instead of full-blob `finance.vault` overwrites.

---

## 1. Base URL, Security & Headers

- **Base URL:** `http://127.0.0.1:<ephemeral_port>` (bound strictly to loopback; never `0.0.0.0`).
- **Launcher:** `frontend/Start.cmd` runs `py -3 -I -B localhost.py` (with `sys.path.insert(0, str(ROOT.parent))` so `config`, `db`, and `status` import cleanly under `-I`).
- **Data directory:** Respects `FINANCE_DATA_DIR` via `config.DATA_DIR`. `server.lock` lives in `config.DATA_DIR`.
- **Static assets (`GET`):** `/`, `/dist/app.js`, `/dist/style.css`, `/dist/400Regular.ttf`, `/dist/700Bold.ttf`.
- **Required headers on all `/api/*` requests:**
  - `Host: 127.0.0.1:<port>`
  - `Sec-Fetch-Site: same-origin`
  - `X-Session-Token: <token>` (injected into `<meta name="session" content="...">` in `Open.html`)
  - On `POST` / `PATCH` / `DELETE`:
    - `Origin: http://127.0.0.1:<port>`
    - `Content-Type: application/json` (when sending a JSON body)
- **Response headers:** `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`, and the existing strict CSP.

---

## 2. Shared Data Conventions

| Convention | Rule |
| :--- | :--- |
| **IDs** | Always serialized as **strings** (e.g., `"1"`, `"42"`) so frontend `===`, `<select>`, and `data-do="edit:tx:ID"` checks work unchanged. |
| **Money** | Exact **integer cents**. Negative = outflow/expense, positive = inflow/income (e.g., `-14915` = `-$149.15`, `27680` = `$276.80`). |
| **Percentages / Rates** | Exact **basis points** (`2500` = `25.00%`, `600` = `6.00%`). |
| **Dates (`tx.date`, `bills.due`, `accounts.through`)** | ISO `YYYY-MM-DD`. |
| **Snapshot `as_of`** | `csv_import` and `email_eod` use `YYYY-MM-DD`; `email_available` uses full ISO timestamps with timezone offset (e.g., `"2026-12-29T08:03:00-05:00"`). |
| **Null / Missing** | Explicit `null` when absent. |

### Category Mapping (SQLite <-> Frontend)

The frontend's `categories` array should include `"Uncategorized"` and `"Debt Settlement"` (with hex colors in `colors`) so donut chart slices sum to the center total.

| SQLite `transactions.category` / flags | Frontend `tx.cat` |
| :--- | :--- |
| `is_internal_transfer = 1` | `"Transfer"` |
| `NULL` (and `amount_cents > 0`) | `"Income"` |
| `NULL` (and `amount_cents < 0`) | `"Uncategorized"` |
| `"debt_settlement"` | `"Debt Settlement"` |
| Any standard category name | Passed through as-is |

When the frontend saves `cat: "Uncategorized"`, the backend stores `category = NULL`. When saving `cat: "Transfer"`, the backend sets `is_internal_transfer = 1`.

---

## 3. Read Endpoints

### `GET /api/snapshot`

Replaces `accessVault()` on startup. Opens `finance.db` read-only (`?mode=ro`) and returns the full in-memory shape expected by `app.js`.

**Response `200 OK`:**

```json
{
  "accounts": [
    {
      "id": "1",
      "name": "Chase Checking",
      "account_type": "checking",
      "opening": 125000,
      "through": "2026-12-30"
    }
  ],
  "tx": [
    {
      "id": "42",
      "a": "1",
      "date": "2026-12-28",
      "name": "AMAZON PRIME PMTS",
      "amount": -14915,
      "cat": "Shopping",
      "source": "csv_import",
      "status": "posted"
    },
    {
      "id": "99",
      "a": "1",
      "date": "2026-12-17",
      "name": "BEYONDFINANC_CFT",
      "amount": -16003,
      "cat": "Debt Settlement",
      "source": "csv_import",
      "status": "posted"
    }
  ],
  "budgets": [
    {
      "id": "1",
      "name": "Groceries",
      "target": 40000
    }
  ],
  "bills": [
    {
      "id": "1",
      "name": "Internet",
      "amount": 6500,
      "due": "2027-01-15",
      "cycle": "Monthly",
      "detected": "internet"
    }
  ],
  "goals": [
    {
      "id": "1",
      "name": "Emergency Fund",
      "goal_type": "emergency_fund",
      "target": 100000,
      "amount": 25000,
      "target_date": null,
      "priority": 1
    }
  ],
  "debts": [],
  "retirement": [],
  "dismissed": ["steamgames"]
}
```

**Backend notes:**
- `accounts[].opening` is synthesized so `app.js`'s `amt(a, date)` matches Chase's latest `csv_import` balance snapshot:
  `opening = latest_csv_balance_cents - sum(posted_tx_amount_cents <= latest_csv_as_of)`.
- `tx[].to` is omitted for single-sided CSV transfers (`is_internal_transfer = 1`, `source = "csv_import"`), matching `app.js`'s existing single-sided transfer UI.
- `tx[].source` is `"csv_import"`, `"gmail_alert"`, or `"manual"`.
- `tx[].status` is `"posted"` or `"pending"`.

---

### `GET /api/status`

Powered by the same `build_status_report(conn)` helper as `python status.py --json` (direct Python import—no subprocess spawned).

**Query parameters (optional):**
- `top` (int, default `15`): number of top uncategorized outflow merchants.
- `stale_days` (int, default `7`): age threshold for flagging unmatched `gmail_alert` placeholders.

**Response `200 OK`:**

```json
{
  "generated_on": "2026-12-30",
  "db_size_bytes": 163840,
  "accounts": [
    {
      "id": "1",
      "name": "Chase Checking",
      "account_type": "checking",
      "tx_count": 120,
      "first_date": "2026-10-01",
      "last_date": "2026-12-30",
      "csv_pending": 0,
      "alert_placeholders": 1,
      "internal_transfers": 6,
      "latest_balances": {
        "csv_import": { "as_of": "2026-12-30", "balance_cents": 84210 },
        "email_eod": { "as_of": "2026-12-29", "balance_cents": 84210 },
        "email_available": { "as_of": "2026-12-29T08:03:00-05:00", "balance_cents": -13850 }
      }
    }
  ],
  "gmail": {
    "total_processed": 100,
    "latest_received": "2026-12-30T05:31:42+00:00",
    "by_kind": {
      "transaction_alert": 22,
      "eod_balance": 28,
      "available_balance": 6,
      "ignored": 44,
      "unparsed": 0
    },
    "awaiting_csv_link": 1,
    "ignored_reasons": {
      "statement ready notice": 4,
      "credit-report past-due alert": 3,
      "overdraft/declined notice": 2
    }
  },
  "placeholders": [
    {
      "id": "2819",
      "account_name": "Chase Checking",
      "posting_date": "2026-12-22",
      "age_days": 8,
      "is_aged": true,
      "amount_cents": -419,
      "description": "STEAMGAMES.COM 42595"
    }
  ],
  "uncategorized": {
    "categorized_count": 30,
    "uncategorized_non_transfer_count": 84,
    "uncategorized_inflow_count": 6,
    "top_outflows": [
      { "merchant": "EXAMPLE GROCERY", "count": 4, "total_cents": -18240 }
    ]
  },
  "tracking": {
    "settlement_program": [],
    "enrolled_debts_summary": [],
    "savings_goals_count": 1,
    "retirement_snapshots_count": 0
  }
}
```

---

## 4. Write Endpoints

All write endpoints validate input, update `finance.db` inside a transaction, and return JSON. On `POST`, the server assigns the SQLite ID and returns the created record (with `id` as a string).

### Accounts (`/api/accounts`)
- `POST /api/accounts` — Create an account.
  - Body: `{ "name": "Chase Checking", "account_type": "checking", "opening": 0 }`
  - Returns `201 Created`: created account object.
- `PATCH /api/accounts/:id` — Rename account (or adjust manual balance snapshot).
  - Returns `200 OK`: updated account object.
- `DELETE /api/accounts/:id` — Delete account only if it has no transactions (`409 Conflict` otherwise).
  - Returns `200 OK`: `{ "deleted": "<id>" }`.

### Transactions (`/api/tx`)
- `POST /api/tx` — Insert a manual transaction (`source = "manual"`, `status = "posted"`).
  - Body: `{ "a": "1", "name": "Coffee", "amount": -550, "date": "2026-12-30", "cat": "Dining" }`
  - Returns `201 Created`: created `tx` object.
- `PATCH /api/tx/:id` — Update `name`, `amount`, `date`, or `cat` (mapped via Category Mapping above). Account (`a`) cannot be changed on `csv_import` rows (`400 Bad Request`).
  - Returns `200 OK`: updated `tx` object.
- `DELETE /api/tx/:id` — Delete a transaction. If it is a `gmail_alert` placeholder, automatically unlinks `processed_emails.linked_transaction_id` and marks that email `ignored` so it isn't re-created on the next sync.
  - Returns `200 OK`: `{ "deleted": "<id>" }`.

### Budgets (`/api/budgets`)
- `POST /api/budgets` — Body: `{ "name": "Groceries", "target": 40000 }`. Returns `201 Created`.
- `PATCH /api/budgets/:id` — Body: `{ "name"?: string, "target"?: int }`. Returns `200 OK`.
- `DELETE /api/budgets/:id` — Returns `200 OK`: `{ "deleted": "<id>" }`.

### Recurring Bills (`/api/bills`)
- `POST /api/bills` — Body: `{ "name": "Internet", "amount": 6500, "due": "2027-01-15", "cycle": "Monthly", "detected"?: "internet" }`. Returns `201 Created`.
- `PATCH /api/bills/:id` — Body: partial bill fields. Returns `200 OK`.
- `DELETE /api/bills/:id` — Returns `200 OK`: `{ "deleted": "<id>" }`.

### Savings Goals (`/api/goals`)
- `POST /api/goals` — Body: `{ "name": "Emergency Fund", "target": 100000, "amount": 25000, "goal_type"?: "emergency_fund" | "goal", "target_date"?: "YYYY-MM-DD" | null, "priority"?: 1 }`. Returns `201 Created`.
- `PATCH /api/goals/:id` — Body: partial goal fields. Returns `200 OK`.
- `DELETE /api/goals/:id` — Returns `200 OK`: `{ "deleted": "<id>" }`.

### Dismissed Recurring Suggestions (`/api/dismissed`)
- `POST /api/dismissed` — Body: `{ "detected": "netflix" }`. Idempotent (`INSERT OR IGNORE`).
  - Returns `200 OK`: `{ "dismissed": "netflix" }`.

---

## 5. Error Format & Status Codes

All `/api/*` errors return JSON:

```json
{ "error": "Human-readable message explaining what failed." }
```

| Code | Meaning |
| :--- | :--- |
| `400` | Invalid JSON, missing/bad field, malformed date or amount, or disallowed edit. |
| `403` | Failed `Host`, `Origin`, `Sec-Fetch-Site`, or `X-Session-Token` check. |
| `404` | Unknown endpoint or record ID not found. |
| `409` | Conflict (e.g., duplicate account/budget name, or deleting an account with transactions). |
| `500` | Unexpected SQLite or server error. |

---

## 6. Deferred / Optional Endpoints

- `POST /api/import-csv` — Pending decision with Dylan on whether CSV import stays CLI-only for v1 or routes through `import_chase_csv.py`.