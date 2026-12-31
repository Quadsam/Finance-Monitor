import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from config import DB_PATH

TRAILING_DATE_RE = re.compile(r"\s+\d{2}/\d{2}$")
TRAILING_CARD4_RE = re.compile(r"\s+\d{4}$")
LEADING_POS_RE = re.compile(r"^POS\s+DEBIT\s+", re.IGNORECASE)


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


def open_readonly_connection(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise FileNotFoundError(
            f"Database not found at {db_path}. Run `python db.py` or import a CSV first."
        )
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def get_existing_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows}


def print_header(db_path: Path, tables: set[str]) -> None:
    size_kb = db_path.stat().st_size / 1024
    print(f"Finance Monitor Status — {date.today().isoformat()}")
    print(f"DB: {db_path} ({size_kb:.1f} KB, read-only, {len(tables)} table(s))")


def print_accounts_and_balances(conn: sqlite3.Connection, tables: set[str]) -> None:
    print("\n== Accounts & Latest Balances ==")
    if "accounts" not in tables or "transactions" not in tables:
        print("  (accounts/transactions tables not initialized)")
        return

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
            f"CSV pending: {acct['csv_pending'] or 0} | "
            f"Gmail placeholders: {acct['alert_placeholders'] or 0} | "
            f"Internal transfers: {acct['internal_transfers'] or 0}"
        )

        if not has_snapshots:
            continue

        snap_rows = conn.execute(
            """
            SELECT source, as_of, balance_cents, id
            FROM balance_snapshots
            WHERE account_id = ?
            """,
            (acct["id"],),
        ).fetchall()

        latest_by_source: dict[str, sqlite3.Row] = {}
        for row in snap_rows:
            src = row["source"]
            key = (parse_as_of_sort_key(row["as_of"]), row["id"])
            prev = latest_by_source.get(src)
            if prev is None or key > (parse_as_of_sort_key(prev["as_of"]), prev["id"]):
                latest_by_source[src] = row

        for src in ("csv_import", "email_eod", "email_available", "manual"):
            row = latest_by_source.get(src)
            if row is not None:
                print(
                    f"    Latest {src:<15}: {format_cents(row['balance_cents']):>11} "
                    f"(as of {row['as_of']})"
                )

        if not latest_by_source:
            print("    Balances: none recorded")


def print_gmail_status(conn: sqlite3.Connection, tables: set[str]) -> None:
    print("\n== Gmail Ingestion (processed_emails) ==")
    if "processed_emails" not in tables:
        print("  (processed_emails table not initialized)")
        return

    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(processed_emails)").fetchall()
    }
    has_payload = "alert_payload_json" in cols

    total_row = conn.execute(
        "SELECT COUNT(*) AS cnt, MAX(received_at) AS latest FROM processed_emails"
    ).fetchone()
    total = total_row["cnt"]
    if total == 0:
        print("  No emails ingested yet.")
        return

    print(f"  Total processed: {total:,} | Latest received: {total_row['latest']}")

    kind_rows = conn.execute(
        """
        SELECT COALESCE(email_kind, 'NULL') AS kind, COUNT(*) AS cnt
        FROM processed_emails
        GROUP BY kind
        ORDER BY cnt DESC, kind
        """
    ).fetchall()
    for row in kind_rows:
        print(f"    {row['kind']:<18}: {row['cnt']:,}")

    unlinked_alerts = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM processed_emails pe
        LEFT JOIN transactions t ON t.id = pe.linked_transaction_id
        WHERE pe.email_kind = 'transaction_alert'
          AND (pe.linked_transaction_id IS NULL OR t.source = 'gmail_alert')
        """
    ).fetchone()["cnt"]
    if unlinked_alerts:
        print(f"  Alerts awaiting posted CSV link: {unlinked_alerts}")

    unparsed_count = next((r["cnt"] for r in kind_rows if r["kind"] == "unparsed"), 0)
    if unparsed_count:
        print(
            f"  [!] {unparsed_count} unparsed email(s) — inspect with "
            "`python ingest_gmail.py --reprocess-unparsed --dry-run --show-unparsed-summary`"
        )

    if has_payload:
        ignored_rows = conn.execute(
            """
            SELECT alert_payload_json
            FROM processed_emails
            WHERE email_kind = 'ignored'
            """
        ).fetchall()
        if ignored_rows:
            reasons: Counter[str] = Counter()
            for row in ignored_rows:
                raw = row["alert_payload_json"]
                if not raw:
                    reasons["no reason / auth failed"] += 1
                    continue
                try:
                    data = json.loads(raw)
                    reason = str(data.get("reason") or "unspecified")
                except (TypeError, ValueError):
                    reason = "invalid payload json"
                reasons[reason] += 1
            print("  Ignored breakdown:")
            for reason, cnt in reasons.most_common():
                print(f"    - {reason}: {cnt:,}")


def print_pending_and_placeholders(
    conn: sqlite3.Connection, tables: set[str], stale_days: int
) -> None:
    print(f"\n== Pending Rows & Gmail Placeholders (aged >= {stale_days}d flagged) ==")
    if "transactions" not in tables or "accounts" not in tables:
        print("  (transactions table not initialized)")
        return

    csv_pending = conn.execute(
        """
        SELECT t.id, a.name AS account_name, t.posting_date, t.amount_cents, t.description
        FROM transactions t
        JOIN accounts a ON a.id = t.account_id
        WHERE t.source = 'csv_import' AND t.status = 'pending'
        ORDER BY t.posting_date ASC, t.id ASC
        """
    ).fetchall()

    placeholders = conn.execute(
        """
        SELECT t.id, a.name AS account_name, t.posting_date, t.amount_cents,
               t.status, t.description
        FROM transactions t
        JOIN accounts a ON a.id = t.account_id
        WHERE t.source = 'gmail_alert'
        ORDER BY t.posting_date ASC, t.id ASC
        """
    ).fetchall()

    today = date.today()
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
            try:
                age_days = (today - date.fromisoformat(row["posting_date"])).days
            except ValueError:
                age_days = -1
            flag = " [AGED]" if age_days >= stale_days else ""
            age_label = f"{age_days}d" if age_days >= 0 else "?d"
            print(
                f"    #{row['id']:<5} {row['posting_date']} ({age_label:>3}){flag} | "
                f"{format_cents(row['amount_cents']):>10} | {row['description'][:46]}"
            )


def print_uncategorized_summary(
    conn: sqlite3.Connection, tables: set[str], top_n: int
) -> None:
    print(f"\n== Top Uncategorized Outflows (top {top_n}) ==")
    if "transactions" not in tables:
        print("  (transactions table not initialized)")
        return

    cat_counts = conn.execute(
        """
        SELECT
            SUM(CASE WHEN category IS NOT NULL THEN 1 ELSE 0 END) AS categorized,
            SUM(CASE WHEN category IS NULL AND is_internal_transfer = 0 THEN 1 ELSE 0 END) AS uncat_non_transfer,
            SUM(CASE WHEN category IS NULL AND is_internal_transfer = 0 AND amount_cents > 0 THEN 1 ELSE 0 END) AS uncat_inflows
        FROM transactions
        """
    ).fetchone()
    print(
        f"  Categorized: {cat_counts['categorized'] or 0:,} | "
        f"Uncategorized (non-transfer): {cat_counts['uncat_non_transfer'] or 0:,} "
        f"(incl. {cat_counts['uncat_inflows'] or 0:,} inflow(s))"
    )

    if top_n <= 0:
        return

    outflows = conn.execute(
        """
        SELECT description, amount_cents
        FROM transactions
        WHERE category IS NULL
          AND is_internal_transfer = 0
          AND amount_cents < 0
        """
    ).fetchall()

    if not outflows:
        print("  No uncategorized outflows.")
        return

    grouped: dict[str, list[int]] = defaultdict(list)
    for row in outflows:
        key = normalize_merchant_key(row["description"])
        grouped[key].append(row["amount_cents"])

    ranked = sorted(
        grouped.items(),
        key=lambda item: (sum(item[1]), -len(item[1]), item[0]),
    )

    for merchant, amounts in ranked[:top_n]:
        total_cents = sum(amounts)
        display = merchant if len(merchant) <= 46 else f"{merchant[:43]}..."
        print(
            f"    {len(amounts):>3}x | {format_cents(total_cents):>11} | {display}"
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


def main() -> None:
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
    args = parser.parse_args()

    try:
        conn = open_readonly_connection(args.db)
    except FileNotFoundError as exc:
        print(exc)
        return

    with closing(conn):
        tables = get_existing_tables(conn)
        print_header(args.db, tables)
        print_accounts_and_balances(conn, tables)
        print_gmail_status(conn, tables)
        print_pending_and_placeholders(conn, tables, args.stale_days)
        print_uncategorized_summary(conn, tables, max(0, args.top))
        print_tracking_tables(conn, tables)


if __name__ == "__main__":
    main()
