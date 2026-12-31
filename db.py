import sqlite3
from pathlib import Path
from config import DB_PATH

BALANCE_SNAPSHOTS_DDL = """
CREATE TABLE IF NOT EXISTS balance_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    as_of TEXT NOT NULL,                        -- YYYY-MM-DD (csv/eod) or ISO timestamp (email_available)
    balance_cents INTEGER NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('csv_import', 'email_eod', 'email_available', 'manual')),
    source_ref TEXT,                            -- CSV filename or Gmail message_id
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (account_id, as_of, source)
);
"""

PROCESSED_EMAILS_DDL = """
CREATE TABLE IF NOT EXISTS processed_emails (
    message_id TEXT PRIMARY KEY,
    received_at TEXT NOT NULL,
    sender TEXT,
    subject TEXT,
    email_kind TEXT CHECK (email_kind IN ('transaction_alert', 'eod_balance', 'available_balance', 'ignored', 'unparsed')),
    linked_transaction_id INTEGER REFERENCES transactions(id),
    alert_payload_json TEXT,
    processed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

SCHEMA_SQL = f"""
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
    to_account_id INTEGER REFERENCES accounts(id),  -- Used by single-row manual transfers
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_tx_account_date
    ON transactions(account_id, posting_date);

CREATE INDEX IF NOT EXISTS idx_tx_amount_date
    ON transactions(amount_cents, posting_date);

{BALANCE_SNAPSHOTS_DDL}

{PROCESSED_EMAILS_DDL}

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL UNIQUE COLLATE NOCASE,
    target_cents INTEGER NOT NULL CHECK (target_cents > 0),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS recurring_bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    due_date TEXT NOT NULL,                     -- ISO YYYY-MM-DD
    cycle TEXT NOT NULL
        CHECK (cycle IN ('Weekly', 'Biweekly', 'Monthly', 'Quarterly', 'Yearly')),
    detected_key TEXT NOT NULL UNIQUE,          -- Normalized merchant key matching app.js
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS dismissed_recurring (
    detected_key TEXT PRIMARY KEY,
    dismissed_at TEXT NOT NULL DEFAULT (datetime('now'))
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
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def ensure_migrations(conn: sqlite3.Connection) -> None:
    try:
        bs_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'balance_snapshots'"
        ).fetchone()
        if bs_row and "'email_available'" not in bs_row["sql"]:
            conn.execute("DROP TABLE IF EXISTS balance_snapshots_new;")
            conn.execute(
                BALANCE_SNAPSHOTS_DDL.replace(
                    "CREATE TABLE IF NOT EXISTS balance_snapshots",
                    "CREATE TABLE balance_snapshots_new",
                    1,
                )
            )
            conn.execute(
                """
                INSERT INTO balance_snapshots_new (
                    id, account_id, as_of, balance_cents, source, source_ref, created_at
                )
                SELECT id, account_id, as_of, balance_cents, source, source_ref, created_at
                FROM balance_snapshots;
                """
            )
            conn.execute("DROP TABLE balance_snapshots;")
            conn.execute("ALTER TABLE balance_snapshots_new RENAME TO balance_snapshots;")
            print("Migrated balance_snapshots (added 'email_available' source).")

        pe_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'processed_emails'"
        ).fetchone()
        if pe_row:
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(processed_emails)").fetchall()
            }
            if "'available_balance'" not in pe_row["sql"]:
                payload_expr = "alert_payload_json" if "alert_payload_json" in cols else "NULL"
                conn.execute("DROP TABLE IF EXISTS processed_emails_new;")
                conn.execute(
                    PROCESSED_EMAILS_DDL.replace(
                        "CREATE TABLE IF NOT EXISTS processed_emails",
                        "CREATE TABLE processed_emails_new",
                        1,
                    )
                )
                conn.execute(
                    f"""
                    INSERT INTO processed_emails_new (
                        message_id, received_at, sender, subject, email_kind,
                        linked_transaction_id, alert_payload_json, processed_at
                    )
                    SELECT message_id, received_at, sender, subject, email_kind,
                           linked_transaction_id, {payload_expr}, processed_at
                    FROM processed_emails;
                    """
                )
                conn.execute("DROP TABLE processed_emails;")
                conn.execute("ALTER TABLE processed_emails_new RENAME TO processed_emails;")
                print("Migrated processed_emails (added 'available_balance' kind).")
            elif "alert_payload_json" not in cols:
                conn.execute(
                    "ALTER TABLE processed_emails ADD COLUMN alert_payload_json TEXT;"
                )
                print("Migrated processed_emails (added alert_payload_json column).")

        tx_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(transactions)").fetchall()
        }
        if tx_cols and "to_account_id" not in tx_cols:
            conn.execute(
                "ALTER TABLE transactions ADD COLUMN to_account_id INTEGER REFERENCES accounts(id);"
            )
            print("Migrated transactions (added to_account_id column).")
        if tx_cols:
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tx_to_account
                    ON transactions(to_account_id);
                """
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db(db_path: Path = DB_PATH) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executescript(SCHEMA_SQL)
            ensure_migrations(conn)
    finally:
        conn.close()
    print(f"Database ready at: {db_path}")


if __name__ == "__main__":
    init_db()
