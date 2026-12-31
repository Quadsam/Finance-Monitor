import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from config import DB_PATH

BALANCE_SOURCE_ORDER = ("csv_import", "email_eod", "email_available", "manual")
TRACKING_TABLES = (
    "settlement_program",
    "enrolled_debts",
    "savings_goals",
    "retirement_snapshots",
)

TRAILING_DATE_RE = re.compile(r"\s+\d{2}/\d{2}$")
TRAILING_CARD4_RE = re.compile(r"\s+\d{4}$")
LEADING_POS_RE = re.compile(r"^POS\s+DEBIT\s+", re.IGNORECASE)


def configure_utf8_io() -> None:
    """Ensure piped stdout/stderr on Windows handles Unicode without cp1252 errors."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def format_cents(cents: int | None) -> str:
    if cents is None:
        return "—"
    sign = "-" if cents < 0 else ""
    abs_c = abs(cents)
    return f"{sign}${abs_c // 100:,}.{abs_c % 100:02d}"


def format_bps(bps: int | None) -> str:
    if bps is None:
        return "—"
    return f"{bps / 100:.2f}%"


def parse_as_of_sort_key(as_of: str) -> tuple[int, float, str]:
    """Sort full ISO timestamps accurately across time zones and YYYY-MM-DD dates."""
    if not as_of:
        return (0, 0.0, "")
    raw = as_of.strip()
    if len(raw) == 10:
        try:
            d = date.fromisoformat(raw)
            dt = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            return (1, dt.timestamp(), raw)
        except ValueError:
            return (0, 0.0, raw)
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (1, dt.timestamp(), raw)
    except ValueError:
        return (0, 0.0, raw)


def normalize_merchant_key(description: str) -> str:
    text = re.sub(r"\s+", " ", description).strip()
    text = LEADING_POS_RE.sub("", text)
    text = TRAILING_DATE_RE.sub("", text)
    text = TRAILING_CARD4_RE.sub("", text)
    text = TRAILING_DATE_RE.sub("", text)
    return text.upper().strip() or description.upper().strip()


def open_readonly_connection(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Database not found at {path}. Run `python db.py` or import a CSV first."
        )
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def get_existing_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
        """
    ).fetchall()
    return {row["name"] for row in rows}


def get_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    # Table names come strictly from sqlite_master / internal constants.
    rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {row["name"] for row in rows}


def _file_stat_sig(path: Path) -> list[int] | None:
    try:
        st = path.stat()
        return [st.st_size, st.st_mtime_ns]
    except FileNotFoundError:
        return None


def build_data_version(
    conn: sqlite3.Connection,
    db_path: Path,
    tables: set[str],
    db_stat_sig: list[int] | None = None,
) -> str:
    """Compute a short SHA-256 token from DB file metadata and cheap table aggregates."""
    wal_path = db_path.with_name(f"{db_path.name}-wal")
    fingerprint: dict[str, object] = {
        "db_stat": db_stat_sig if db_stat_sig is not None else _file_stat_sig(db_path),
        "wal_stat": _file_stat_sig(wal_path),
        "tables": sorted(tables),
        "agg": {},
    }
    agg: dict[str, list[object]] = {}

    if "accounts" in tables:
        row = conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(id), 0) FROM accounts"
        ).fetchone()
        agg["accounts"] = list(row)

    if "transactions" in tables:
        cols = get_table_columns(conn, "transactions")
        exprs = [
            "COUNT(*)",
            "COALESCE(MAX(id), 0)",
            "COALESCE(SUM(amount_cents), 0)",
            "COALESCE(MAX(posting_date), '')",
            "COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0)",
            "COALESCE(SUM(CASE WHEN category IS NOT NULL THEN 1 ELSE 0 END), 0)",
            "COALESCE(SUM(LENGTH(COALESCE(category, ''))), 0)",
            "COALESCE(SUM(CASE WHEN is_internal_transfer = 1 THEN 1 ELSE 0 END), 0)",
            "COALESCE(SUM(CASE WHEN matched_email_id IS NOT NULL THEN 1 ELSE 0 END), 0)",
        ]
        if "notes" in cols:
            exprs.append("COALESCE(SUM(LENGTH(COALESCE(notes, ''))), 0)")
        if "to_account_id" in cols:
            exprs.append("COALESCE(SUM(CASE WHEN to_account_id IS NOT NULL THEN 1 ELSE 0 END), 0)")
        row = conn.execute(f"SELECT {', '.join(exprs)} FROM transactions").fetchone()
        agg["transactions"] = list(row)

    if "balance_snapshots" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(balance_cents), 0), COALESCE(MAX(as_of), '')
            FROM balance_snapshots
            """
        ).fetchone()
        agg["balance_snapshots"] = list(row)

    if "processed_emails" in tables:
        cols = get_table_columns(conn, "processed_emails")
        exprs = [
            "COUNT(*)",
            "COALESCE(MAX(received_at), '')",
            "COALESCE(SUM(CASE WHEN email_kind = 'unparsed' THEN 1 ELSE 0 END), 0)",
            "COALESCE(SUM(CASE WHEN linked_transaction_id IS NOT NULL THEN 1 ELSE 0 END), 0)",
        ]
        if "processed_at" in cols:
            exprs.append("COALESCE(MAX(processed_at), '')")
        row = conn.execute(f"SELECT {', '.join(exprs)} FROM processed_emails").fetchone()
        agg["processed_emails"] = list(row)

    if "budgets" in tables:
        row = conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(id), 0), COALESCE(SUM(target_cents), 0) FROM budgets"
        ).fetchone()
        agg["budgets"] = list(row)

    if "recurring_bills" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(amount_cents), 0), COALESCE(MAX(due_date), '')
            FROM recurring_bills
            """
        ).fetchone()
        agg["recurring_bills"] = list(row)

    if "dismissed_recurring" in tables:
        cols = get_table_columns(conn, "dismissed_recurring")
        exprs = ["COUNT(*)"]
        if "dismissed_at" in cols:
            exprs.append("COALESCE(MAX(dismissed_at), '')")
        row = conn.execute(
            f"SELECT {', '.join(exprs)} FROM dismissed_recurring"
        ).fetchone()
        agg["dismissed_recurring"] = list(row)

    if "settlement_program" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(escrow_balance_cents), 0),
                   COALESCE(SUM(monthly_draft_cents), 0)
            FROM settlement_program
            """
        ).fetchone()
        agg["settlement_program"] = list(row)

    if "enrolled_debts" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(original_enrolled_cents), 0)
            FROM enrolled_debts
            """
        ).fetchone()
        agg["enrolled_debts"] = list(row)

    if "savings_goals" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(current_cents), 0), COALESCE(SUM(target_cents), 0)
            FROM savings_goals
            """
        ).fetchone()
        agg["savings_goals"] = list(row)

    if "retirement_snapshots" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(id), 0),
                   COALESCE(SUM(balance_cents), 0), COALESCE(MAX(as_of_date), '')
            FROM retirement_snapshots
            """
        ).fetchone()
        agg["retirement_snapshots"] = list(row)

    fingerprint["agg"] = agg
    canonical = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(canonical).hexdigest()[:16]


def build_accounts_section(
    conn: sqlite3.Connection, tables: set[str]
) -> list[dict[str, object]]:
    if "accounts" not in tables or "transactions" not in tables:
        return []

    accounts = conn.execute(
        """
        SELECT a.id,
               a.name,
               a.account_type,
               COUNT(t.id) AS tx_count,
               MIN(t.posting_date) AS first_date,
               MAX(t.posting_date) AS last_date,
               SUM(CASE WHEN t.status = 'pending' AND t.source = 'csv_import' THEN 1 ELSE 0 END) AS csv_pending,
               SUM(CASE WHEN t.source = 'gmail_alert' THEN 1 ELSE 0 END) AS alert_placeholders,
               SUM(CASE WHEN t.is_internal_transfer = 1 THEN 1 ELSE 0 END) AS internal_transfers
        FROM accounts a
        LEFT JOIN transactions t ON t.account_id = a.id
        GROUP BY a.id
        ORDER BY a.id
        """
    ).fetchall()

    has_snapshots = "balance_snapshots" in tables
    result: list[dict[str, object]] = []
    for acct in accounts:
        latest_by_source: dict[str, sqlite3.Row] = {}
        if has_snapshots:
            snap_rows = conn.execute(
                """
                SELECT source, as_of, balance_cents, id
                FROM balance_snapshots
                WHERE account_id = ?
                """,
                (acct["id"],),
            ).fetchall()
            for row in snap_rows:
                src = row["source"]
                key = (parse_as_of_sort_key(row["as_of"]), row["id"])
                prev = latest_by_source.get(src)
                if prev is None or key > (
                    parse_as_of_sort_key(prev["as_of"]),
                    prev["id"],
                ):
                    latest_by_source[src] = row

        ordered_sources = list(BALANCE_SOURCE_ORDER) + sorted(
            src for src in latest_by_source if src not in BALANCE_SOURCE_ORDER
        )
        latest_balances: dict[str, dict[str, object]] = {}
        for src in ordered_sources:
            row = latest_by_source.get(src)
            if row is not None:
                latest_balances[src] = {
                    "balance_cents": row["balance_cents"],
                    "as_of": row["as_of"],
                }

        result.append(
            {
                "id": str(acct["id"]),
                "name": acct["name"],
                "account_type": acct["account_type"],
                "tx_count": acct["tx_count"] or 0,
                "first_date": acct["first_date"],
                "last_date": acct["last_date"],
                "csv_pending_count": acct["csv_pending"] or 0,
                "gmail_placeholder_count": acct["alert_placeholders"] or 0,
                "internal_transfer_count": acct["internal_transfers"] or 0,
                "latest_balances": latest_balances,
            }
        )
    return result


def build_gmail_section(
    conn: sqlite3.Connection, tables: set[str]
) -> dict[str, object]:
    if "processed_emails" not in tables:
        return {
            "total_processed": 0,
            "latest_received_at": None,
            "by_kind": {},
            "awaiting_csv_link": 0,
            "unparsed_count": 0,
            "ignored_reasons": {},
        }

    cols = get_table_columns(conn, "processed_emails")
    has_payload = "alert_payload_json" in cols

    total_row = conn.execute(
        "SELECT COUNT(*) AS cnt, MAX(received_at) AS latest FROM processed_emails"
    ).fetchone()
    total = total_row["cnt"] or 0
    if total == 0:
        return {
            "total_processed": 0,
            "latest_received_at": None,
            "by_kind": {},
            "awaiting_csv_link": 0,
            "unparsed_count": 0,
            "ignored_reasons": {},
        }

    kind_rows = conn.execute(
        """
        SELECT COALESCE(email_kind, 'NULL') AS kind, COUNT(*) AS cnt
        FROM processed_emails
        GROUP BY kind
        ORDER BY cnt DESC, kind
        """
    ).fetchall()
    by_kind = {row["kind"]: row["cnt"] for row in kind_rows}

    if "transactions" in tables:
        awaiting_csv_link = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM processed_emails pe
            LEFT JOIN transactions t ON t.id = pe.linked_transaction_id
            WHERE pe.email_kind = 'transaction_alert'
              AND (pe.linked_transaction_id IS NULL OR t.source = 'gmail_alert')
            """
        ).fetchone()["cnt"]
    else:
        awaiting_csv_link = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM processed_emails
            WHERE email_kind = 'transaction_alert'
              AND linked_transaction_id IS NULL
            """
        ).fetchone()["cnt"]

    ignored_reasons: dict[str, int] = {}
    if has_payload:
        ignored_rows = conn.execute(
            """
            SELECT alert_payload_json
            FROM processed_emails
            WHERE email_kind = 'ignored'
            """
        ).fetchall()
        if ignored_rows:
            counts: Counter[str] = Counter()
            for row in ignored_rows:
                raw = row["alert_payload_json"]
                if not raw:
                    counts["no reason / auth failed"] += 1
                    continue
                try:
                    data = json.loads(raw)
                    reason = str(data.get("reason") or "unspecified")
                except (TypeError, ValueError):
                    reason = "invalid payload json"
                counts[reason] += 1
            ignored_reasons = dict(counts.most_common())

    return {
        "total_processed": total,
        "latest_received_at": total_row["latest"],
        "by_kind": by_kind,
        "awaiting_csv_link": awaiting_csv_link or 0,
        "unparsed_count": by_kind.get("unparsed", 0),
        "ignored_reasons": ignored_reasons,
    }


def _fetch_pending_rows(
    conn: sqlite3.Connection, tables: set[str]
) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    if "transactions" not in tables or "accounts" not in tables:
        return [], []

    csv_pending = conn.execute(
        """
        SELECT t.id, t.account_id, a.name AS account_name, t.posting_date,
               t.amount_cents, t.status, t.description
        FROM transactions t
        JOIN accounts a ON a.id = t.account_id
        WHERE t.source = 'csv_import' AND t.status = 'pending'
        ORDER BY t.posting_date ASC, t.id ASC
        """
    ).fetchall()

    placeholders = conn.execute(
        """
        SELECT t.id, t.account_id, a.name AS account_name, t.posting_date,
               t.amount_cents, t.status, t.description
        FROM transactions t
        JOIN accounts a ON a.id = t.account_id
        WHERE t.source = 'gmail_alert'
        ORDER BY t.posting_date ASC, t.id ASC
        """
    ).fetchall()
    return csv_pending, placeholders


def _compute_age_days(posting_date: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(posting_date)).days
    except ValueError:
        return None


def build_pending_section(
    conn: sqlite3.Connection,
    tables: set[str],
    stale_days: int,
    today: date,
) -> dict[str, object]:
    csv_pending, placeholders = _fetch_pending_rows(conn, tables)
    aged_placeholders: list[dict[str, object]] = []
    for row in placeholders:
        age_days = _compute_age_days(row["posting_date"], today)
        if age_days is not None and age_days >= stale_days:
            aged_placeholders.append(
                {
                    "id": str(row["id"]),
                    "account_id": str(row["account_id"]),
                    "account_name": row["account_name"],
                    "posting_date": row["posting_date"],
                    "age_days": age_days,
                    "amount_cents": row["amount_cents"],
                    "status": row["status"],
                    "description": row["description"],
                }
            )
    return {
        "csv_pending_count": len(csv_pending),
        "gmail_placeholder_count": len(placeholders),
        "aged_placeholders": aged_placeholders,
    }


def build_uncategorized_section(
    conn: sqlite3.Connection, tables: set[str], top_n: int
) -> dict[str, object]:
    if "transactions" not in tables:
        return {
            "categorized_count": 0,
            "uncategorized_non_transfer_count": 0,
            "uncategorized_inflow_count": 0,
            "top_outflows": [],
        }

    cat_counts = conn.execute(
        """
        SELECT
            SUM(CASE WHEN category IS NOT NULL THEN 1 ELSE 0 END) AS categorized,
            SUM(CASE WHEN category IS NULL AND is_internal_transfer = 0 THEN 1 ELSE 0 END) AS uncat_non_transfer,
            SUM(CASE WHEN category IS NULL AND is_internal_transfer = 0 AND amount_cents > 0 THEN 1 ELSE 0 END) AS uncat_inflows
        FROM transactions
        """
    ).fetchone()

    top_outflows: list[dict[str, object]] = []
    if top_n > 0:
        outflows = conn.execute(
            """
            SELECT description, amount_cents
            FROM transactions
            WHERE category IS NULL
              AND is_internal_transfer = 0
              AND amount_cents < 0
            """
        ).fetchall()
        grouped: dict[str, list[int]] = defaultdict(list)
        for row in outflows:
            grouped[normalize_merchant_key(row["description"])].append(
                row["amount_cents"]
            )
        ranked = sorted(
            grouped.items(),
            key=lambda item: (sum(item[1]), -len(item[1]), item[0]),
        )
        for merchant, amounts in ranked[:top_n]:
            top_outflows.append(
                {
                    "merchant": merchant,
                    "count": len(amounts),
                    "total_cents": sum(amounts),
                }
            )

    return {
        "categorized_count": cat_counts["categorized"] or 0,
        "uncategorized_non_transfer_count": cat_counts["uncat_non_transfer"] or 0,
        "uncategorized_inflow_count": cat_counts["uncat_inflows"] or 0,
        "top_outflows": top_outflows,
    }


def build_tracking_section(
    conn: sqlite3.Connection, tables: set[str]
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in TRACKING_TABLES:
        if table in tables:
            row = conn.execute(f'SELECT COUNT(*) AS cnt FROM "{table}"').fetchone()
            counts[f"{table}_count"] = row["cnt"] or 0
        else:
            counts[f"{table}_count"] = 0
    return counts


def build_status_report(
    conn: sqlite3.Connection,
    db_path: Path | str = DB_PATH,
    top_n: int = 15,
    stale_days: int = 7,
    today: date | None = None,
) -> dict[str, object]:
    """Build the API.md GET /api/status dictionary from a read-only connection."""
    path = Path(db_path)
    st = path.stat()
    db_stat_sig = [st.st_size, st.st_mtime_ns]
    tables = get_existing_tables(conn)
    ref_today = today or date.today()
    safe_top = max(0, top_n)
    safe_stale = max(0, stale_days)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_version": build_data_version(conn, path, tables, db_stat_sig=db_stat_sig),
        "db": {
            "name": path.name,
            "size_bytes": st.st_size,
            "tables": sorted(tables),
        },
        "accounts": build_accounts_section(conn, tables),
        "gmail": build_gmail_section(conn, tables),
        "pending": build_pending_section(conn, tables, safe_stale, ref_today),
        "uncategorized": build_uncategorized_section(conn, tables, safe_top),
        "tracking": build_tracking_section(conn, tables),
    }


def print_header(db_path: Path, report: dict[str, object], today: date) -> None:
    db_info = report["db"]
    size_kb = db_info["size_bytes"] / 1024
    table_count = len(db_info["tables"])
    print(f"Finance Monitor Status — {today.isoformat()}")
    print(
        f"DB: {db_path} ({size_kb:.1f} KB, read-only, {table_count} table(s), "
        f"version {report['data_version']})"
    )


def print_accounts_and_balances(
    report: dict[str, object], tables: set[str]
) -> None:
    print("\n== Accounts & Latest Balances ==")
    if "accounts" not in tables or "transactions" not in tables:
        print("  (accounts/transactions tables not initialized)")
        return

    accounts = report["accounts"]
    if not accounts:
        print("  No accounts loaded yet.")
        return

    has_snapshots = "balance_snapshots" in tables
    for acct in accounts:
        span = (
            f"{acct['first_date']} to {acct['last_date']}"
            if acct["first_date"]
            else "no transactions"
        )
        print(f"\n  {acct['name']} ({acct['account_type']})")
        print(
            f"    Transactions: {acct['tx_count']:,} ({span}) | "
            f"CSV pending: {acct['csv_pending_count']} | "
            f"Gmail placeholders: {acct['gmail_placeholder_count']} | "
            f"Internal transfers: {acct['internal_transfer_count']}"
        )
        if not has_snapshots:
            continue

        latest_balances = acct["latest_balances"]
        for src in BALANCE_SOURCE_ORDER:
            entry = latest_balances.get(src)
            if entry is not None:
                print(
                    f"    Latest {src:<15}: {format_cents(entry['balance_cents']):>11} "
                    f"(as of {entry['as_of']})"
                )
        for src in sorted(k for k in latest_balances if k not in BALANCE_SOURCE_ORDER):
            entry = latest_balances[src]
            print(
                f"    Latest {src:<15}: {format_cents(entry['balance_cents']):>11} "
                f"(as of {entry['as_of']})"
            )
        if not latest_balances:
            print("    Balances: none recorded")


def print_gmail_status(report: dict[str, object], tables: set[str]) -> None:
    print("\n== Gmail Ingestion (processed_emails) ==")
    if "processed_emails" not in tables:
        print("  (processed_emails table not initialized)")
        return

    gmail = report["gmail"]
    if gmail["total_processed"] == 0:
        print("  No emails ingested yet.")
        return

    print(
        f"  Total processed: {gmail['total_processed']:,} | "
        f"Latest received: {gmail['latest_received_at']}"
    )
    for kind, cnt in gmail["by_kind"].items():
        print(f"    {kind:<18}: {cnt:,}")

    if gmail["awaiting_csv_link"]:
        print(f"  Alerts awaiting posted CSV link: {gmail['awaiting_csv_link']}")

    if gmail["unparsed_count"]:
        print(
            f"  [!] {gmail['unparsed_count']} unparsed email(s) — inspect with "
            "`python ingest_gmail.py --reprocess-unparsed --dry-run --show-unparsed-summary`"
        )

    ignored_reasons = gmail["ignored_reasons"]
    if ignored_reasons:
        print("  Ignored breakdown:")
        for reason, cnt in ignored_reasons.items():
            print(f"    - {reason}: {cnt:,}")


def print_pending_and_placeholders(
    conn: sqlite3.Connection,
    tables: set[str],
    stale_days: int,
    today: date,
) -> None:
    print(f"\n== Pending Rows & Gmail Placeholders (aged >= {stale_days}d flagged) ==")
    if "transactions" not in tables or "accounts" not in tables:
        print("  (transactions table not initialized)")
        return

    csv_pending, placeholders = _fetch_pending_rows(conn, tables)
    if not csv_pending and not placeholders:
        print("  None — all imported transactions are posted and linked.")
        return

    if csv_pending:
        print(f"  CSV pending ({len(csv_pending)}):")
        for row in csv_pending:
            print(
                f"    #{row['id']:<5} {row['posting_date']} | {row['account_name']} | "
                f"{format_cents(row['amount_cents']):>10} | {row['description'][:52]}"
            )

    if placeholders:
        print(f"  Unmatched gmail_alert placeholders ({len(placeholders)}):")
        for row in placeholders:
            age_days = _compute_age_days(row["posting_date"], today)
            flag = " [AGED]" if age_days is not None and age_days >= stale_days else ""
            age_label = f"{age_days}d" if age_days is not None else "?d"
            print(
                f"    #{row['id']:<5} {row['posting_date']} ({age_label:>3}){flag} | "
                f"{format_cents(row['amount_cents']):>10} | {row['description'][:46]}"
            )


def print_uncategorized_summary(
    report: dict[str, object], tables: set[str], top_n: int
) -> None:
    print(f"\n== Top Uncategorized Outflows (top {top_n}) ==")
    if "transactions" not in tables:
        print("  (transactions table not initialized)")
        return

    uncat = report["uncategorized"]
    print(
        f"  Categorized: {uncat['categorized_count']:,} | "
        f"Uncategorized (non-transfer): {uncat['uncategorized_non_transfer_count']:,} "
        f"(incl. {uncat['uncategorized_inflow_count']:,} inflow(s))"
    )
    if top_n <= 0:
        return

    top_outflows = uncat["top_outflows"]
    if not top_outflows:
        print("  No uncategorized outflows.")
        return

    for item in top_outflows:
        merchant = item["merchant"]
        display = merchant if len(merchant) <= 46 else f"{merchant[:43]}..."
        print(
            f"    {item['count']:>3}x | {format_cents(item['total_cents']):>11} | {display}"
        )


def print_tracking_tables(conn: sqlite3.Connection, tables: set[str]) -> None:
    print("\n== Non-Chase Tracking Tables ==")

    if "settlement_program" in tables:
        rows = conn.execute(
            """
            SELECT provider_name, escrow_balance_cents, monthly_draft_cents,
                   draft_day, monthly_account_fee_cents, settlement_fee_bps
            FROM settlement_program
            ORDER BY id
            """
        ).fetchall()
        if not rows:
            print("  settlement_program   : empty (not seeded yet)")
        else:
            for r in rows:
                day = f"day {r['draft_day']}" if r["draft_day"] else "day ?"
                fee_parts = []
                if r["settlement_fee_bps"] is not None:
                    fee_parts.append(f"fee={format_bps(r['settlement_fee_bps'])}")
                if r["monthly_account_fee_cents"]:
                    fee_parts.append(
                        f"acct_fee={format_cents(r['monthly_account_fee_cents'])}/mo"
                    )
                fee_str = f" | {' '.join(fee_parts)}" if fee_parts else ""
                print(
                    f"  settlement_program   : {r['provider_name']} | "
                    f"escrow={format_cents(r['escrow_balance_cents'])} | "
                    f"draft={format_cents(r['monthly_draft_cents'])} ({day}){fee_str}"
                )

    if "enrolled_debts" in tables:
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt, SUM(original_enrolled_cents) AS orig_cents
            FROM enrolled_debts
            GROUP BY status
            ORDER BY status
            """
        ).fetchall()
        if not rows:
            print("  enrolled_debts       : empty (not seeded yet)")
        else:
            parts = [
                f"{r['status']}={r['cnt']} ({format_cents(r['orig_cents'])})"
                for r in rows
            ]
            print(f"  enrolled_debts       : {', '.join(parts)}")

    if "savings_goals" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt,
                   SUM(current_cents) AS cur_cents,
                   SUM(target_cents) AS tgt_cents
            FROM savings_goals
            """
        ).fetchone()
        if not row["cnt"]:
            print("  savings_goals        : empty (not seeded yet)")
        else:
            print(
                f"  savings_goals        : {row['cnt']} goal(s) | "
                f"{format_cents(row['cur_cents'])} / {format_cents(row['tgt_cents'])}"
            )

    if "retirement_snapshots" in tables:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt, MAX(as_of_date) AS latest_date
            FROM retirement_snapshots
            """
        ).fetchone()
        if not row["cnt"]:
            print("  retirement_snapshots : empty (not seeded yet)")
        else:
            latest = conn.execute(
                """
                SELECT account_name, balance_cents, contribution_bps, as_of_date
                FROM retirement_snapshots
                ORDER BY as_of_date DESC, id DESC
                LIMIT 1
                """
            ).fetchone()
            print(
                f"  retirement_snapshots : {row['cnt']} snapshot(s) | latest "
                f"{latest['account_name']} {format_cents(latest['balance_cents'])} "
                f"(contrib {format_bps(latest['contribution_bps'])}, {latest['as_of_date']})"
            )


def print_text_report(
    conn: sqlite3.Connection,
    db_path: Path,
    report: dict[str, object],
    top_n: int,
    stale_days: int,
    today: date,
) -> None:
    tables = set(report["db"]["tables"])
    print_header(db_path, report, today)
    print_accounts_and_balances(report, tables)
    print_gmail_status(report, tables)
    print_pending_and_placeholders(conn, tables, stale_days, today)
    print_uncategorized_summary(report, tables, top_n)
    print_tracking_tables(conn, tables)


def main() -> None:
    configure_utf8_io()

    parser = argparse.ArgumentParser(
        description="Print a read-only status snapshot of finance.db."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DB_PATH,
        help=f"Path to SQLite database (default: {DB_PATH})",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="Number of top uncategorized outflow merchants to show. Default: 15.",
    )
    parser.add_argument(
        "--stale-days",
        type=int,
        default=7,
        help="Flag gmail_alert placeholders at least this many days old. Default: 7.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output the status report as JSON matching API.md GET /api/status.",
    )
    args = parser.parse_args()

    try:
        conn = open_readonly_connection(args.db)
    except FileNotFoundError as exc:
        if args.json:
            print(
                json.dumps({"error": str(exc), "code": "db_not_found"}),
                file=sys.stderr,
            )
        else:
            print(exc, file=sys.stderr)
        sys.exit(1)

    today = date.today()
    safe_top = max(0, args.top)
    safe_stale = max(0, args.stale_days)

    with closing(conn):
        report = build_status_report(
            conn,
            db_path=args.db,
            top_n=safe_top,
            stale_days=safe_stale,
            today=today,
        )
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print_text_report(conn, args.db, report, safe_top, safe_stale, today)


if __name__ == "__main__":
    main()
