import sqlite3
from pathlib import Path
from config import DATA_DIR, DB_PATH

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    institution TEXT NOT NULL DEFAULT 'Chase',
    account_type TEXT NOT NULL CHECK (account_type IN ('checking', 'savings')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    posting_date TEXT NOT NULL,                 -- ISO YYYY-MM-DD
    details TEXT,                               -- Chase: DEBIT, CREDIT, DSLIP, etc.
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,              -- negative = money out, positive = money in
    tx_type TEXT,                               -- Chase 'Type' column
    balance_cents INTEGER,                      -- Running balance from CSV when present
    check_or_slip TEXT,
    category TEXT,                              -- Populated later by rules or manual edit
    is_internal_transfer INTEGER NOT NULL DEFAULT 0
        CHECK (is_internal_transfer IN (0, 1)),
    notes TEXT,
    source TEXT NOT NULL DEFAULT 'csv_import'
        CHECK (source IN ('csv_import', 'gmail_alert', 'manual')),
    status TEXT NOT NULL DEFAULT 'posted'
        CHECK (status IN ('pending', 'posted')),
    import_hash TEXT NOT NULL UNIQUE,
    matched_email_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tx_account_date
    ON transactions(account_id, posting_date);

CREATE INDEX IF NOT EXISTS idx_tx_amount_date
    ON transactions(amount_cents, posting_date);

CREATE TABLE IF NOT EXISTS balance_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    as_of TEXT NOT NULL,                        -- ISO YYYY-MM-DD (or timestamp for email_eod)
    balance_cents INTEGER NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('csv_import', 'email_eod', 'manual')),
    source_ref TEXT,                            -- CSV filename or Gmail message_id
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (account_id, as_of, source)
);

CREATE TABLE IF NOT EXISTS processed_emails (
    message_id TEXT PRIMARY KEY,
    received_at TEXT NOT NULL,
    sender TEXT,
    subject TEXT,
    email_kind TEXT CHECK (email_kind IN ('transaction_alert', 'eod_balance', 'ignored', 'unparsed')),
    linked_transaction_id INTEGER REFERENCES transactions(id),
    processed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settlement_program (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_name TEXT NOT NULL,
    escrow_balance_cents INTEGER NOT NULL DEFAULT 0,
    monthly_draft_cents INTEGER NOT NULL,
    draft_day INTEGER CHECK (draft_day BETWEEN 1 AND 31),
    monthly_account_fee_cents INTEGER NOT NULL DEFAULT 0,
    settlement_fee_bps INTEGER,                 -- e.g., 2500 = 25.00%
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS enrolled_debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creditor_name TEXT NOT NULL,
    original_enrolled_cents INTEGER NOT NULL,
    current_reported_cents INTEGER,
    status TEXT NOT NULL DEFAULT 'enrolled'
        CHECK (status IN ('enrolled', 'negotiating', 'settled_active', 'paid_off', 'withdrawn')),
    negotiated_settlement_cents INTEGER,
    program_fee_cents INTEGER,
    settled_date TEXT,
    forgiven_cents INTEGER,                     -- Track for Form 1099-C awareness ($600+)
    notes TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS savings_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    goal_type TEXT NOT NULL CHECK (goal_type IN ('emergency_fund', 'goal')),
    target_cents INTEGER NOT NULL,
    current_cents INTEGER NOT NULL DEFAULT 0,
    target_date TEXT,
    priority INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS retirement_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_name TEXT NOT NULL DEFAULT '401(k)',
    as_of_date TEXT NOT NULL,                   -- ISO YYYY-MM-DD
    balance_cents INTEGER NOT NULL,
    contribution_bps INTEGER,                   -- e.g., 600 = 6.00%
    employer_match_cap_bps INTEGER,             -- e.g., 400 = 4.00%
    notes TEXT,
    UNIQUE (account_name, as_of_date)
);
"""


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
    print(f"Database ready at: {db_path}")


if __name__ == "__main__":
    init_db()
