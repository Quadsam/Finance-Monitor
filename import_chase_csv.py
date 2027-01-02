import argparse
import contextlib
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from db import get_connection, init_db

REQUIRED_COLUMNS = {
    "Details",
    "Posting Date",
    "Description",
    "Amount",
    "Type",
    "Balance",
    "Check or Slip #",
}

INTERNAL_TRANSFER_RE = re.compile(
    r"\bonline transfer\s+(to|from)\s+(chk|sav)\b",
    re.IGNORECASE,
)


def normalize_description(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).strip()


def parse_cents(raw: str, field_name: str, row_num: int, allow_blank: bool = False) -> int | None:
    cleaned = raw.strip().replace(",", "").replace("$", "")
    if not cleaned:
        if allow_blank:
            return None
        raise ValueError(f"Row {row_num}: missing required monetary value in '{field_name}'")
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Row {row_num}: invalid amount '{raw}' in '{field_name}'") from exc
    return int((value * 100).to_integral_value(rounding=ROUND_HALF_UP))


def parse_chase_date(raw: str, row_num: int) -> str:
    cleaned = raw.strip()
    try:
        return datetime.strptime(cleaned, "%m/%d/%Y").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Row {row_num}: expected MM/DD/YYYY date, got '{raw}'") from exc


def get_or_create_account(
    conn,
    name: str,
    account_type: str,
    institution: str = "Chase",
) -> int:
    row = conn.execute(
        "SELECT id, account_type FROM accounts WHERE name = ?",
        (name,),
    ).fetchone()
    if row:
        if row["account_type"] != account_type:
            raise ValueError(
                f"Account '{name}' already exists as '{row['account_type']}', "
                f"not '{account_type}'."
            )
        return row["id"]

    cur = conn.execute(
        "INSERT INTO accounts (name, institution, account_type) VALUES (?, ?, ?)",
        (name, institution, account_type),
    )
    return cur.lastrowid


def resolve_account(
    conn,
    *,
    account_id: int | str | None = None,
    account_name: str | None = None,
    account_type: str | None = None,
    institution: str = "Chase",
) -> tuple[int, str]:
    """Resolve an existing account by ID, or get/create one by name and type."""
    if account_id is not None:
        raw_id = str(account_id).strip()
        if not raw_id.isdigit() or int(raw_id) <= 0:
            raise ValueError(f"Invalid account_id '{account_id}'.")
        numeric_id = int(raw_id)
        row = conn.execute(
            "SELECT id, name FROM accounts WHERE id = ?",
            (numeric_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"Account ID {numeric_id} not found.")
        return row["id"], row["name"]

    if not account_name or not account_type:
        raise ValueError("Provide either account_id or both account_name and account_type.")
    if account_type not in ("checking", "savings"):
        raise ValueError(
            f"Invalid account_type '{account_type}'. Expected 'checking' or 'savings'."
        )

    acct_id = get_or_create_account(
        conn, account_name, account_type, institution=institution
    )
    return acct_id, account_name


def compute_import_hash(payload: list) -> str:
    serialized = json.dumps(payload, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def parse_chase_csv(csv_path: Path) -> tuple[list[dict], dict[str, int]]:
    """Parse a Chase checking/savings CSV into normalized rows and daily posted balances."""
    parsed_rows: list[dict] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV file has no header row.")

        headers = {h.strip() for h in reader.fieldnames if h is not None}
        missing = REQUIRED_COLUMNS - headers
        if missing:
            raise ValueError(
                f"CSV is missing expected Chase column(s): {', '.join(sorted(missing))}"
            )

        for row_num, raw_row in enumerate(reader, start=2):
            # Ignore extra empty column created by Chase's trailing comma
            row = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}

            # Skip fully blank trailing lines
            if not any(row.values()):
                continue

            posting_date = parse_chase_date(row["Posting Date"], row_num)
            amount_cents = parse_cents(row["Amount"], "Amount", row_num, allow_blank=False)
            balance_cents = parse_cents(row["Balance"], "Balance", row_num, allow_blank=True)
            description = normalize_description(row["Description"])

            parsed_rows.append(
                {
                    "posting_date": posting_date,
                    "details": row["Details"],
                    "description": description,
                    "amount_cents": amount_cents,
                    "tx_type": row["Type"],
                    "balance_cents": balance_cents,
                    "check_or_slip": row["Check or Slip #"],
                    "is_internal_transfer": 1 if INTERNAL_TRANSFER_RE.search(description) else 0,
                    "status": "pending" if balance_cents is None else "posted",
                }
            )

    if not parsed_rows:
        return [], {}

    # Track daily end-of-day balance from posted rows with a balance column
    first_date = parsed_rows[0]["posting_date"]
    last_date = parsed_rows[-1]["posting_date"]
    newest_first = first_date >= last_date  # Equal dates default to Chase's usual newest-first order

    daily_balances: dict[str, int] = {}
    for item in parsed_rows:
        bal = item["balance_cents"]
        if bal is None:
            continue
        dt = item["posting_date"]
        if newest_first:
            daily_balances.setdefault(dt, bal)
        else:
            daily_balances[dt] = bal

    return parsed_rows, daily_balances


def format_import_summary(result: dict, label: str) -> str:
    summary = (
        f"Imported {label} into '{result['account_name']}' ({result['bank']}): "
        f"{result['inserted']} inserted, {result['skipped']} skipped (already present or duplicate), "
        f"{result['stale_pending_cleared']} stale pending cleared, "
        f"{result['snapshots_recorded']} daily balance snapshot(s) updated."
    )
    if result.get("kept_annotated_pending"):
        summary += (
            f" Warning: {result['kept_annotated_pending']} stale pending row(s) had "
            "categories, notes, or email links and were kept for manual review."
        )
    return summary


def import_csv(
    csv_path: Path | str,
    account_name: str | None = None,
    account_type: str | None = None,
    *,
    account_id: int | str | None = None,
    db_path: Path | str | None = None,
    source_ref: str | None = None,
    clear_stale_pending: bool = False,
) -> dict[str, object]:
    """Import a Chase CSV into SQLite and return a structured summary dict.

    Stale pending cleanup is opt-in (clear_stale_pending=True) because a CSV
    export does not indicate whether it covers every transaction in its date
    range.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    target_db = Path(db_path) if db_path is not None else None
    if target_db is not None:
        init_db(target_db)
    else:
        init_db()

    snapshot_ref = (
        Path(source_ref.replace("\\", "/")).name.strip() if source_ref else path.name
    ) or path.name
    parsed_rows, daily_balances = parse_chase_csv(path)

    conn = get_connection(target_db) if target_db is not None else get_connection()
    try:
        with conn:
            resolved_id, resolved_name = resolve_account(
                conn,
                account_id=account_id,
                account_name=account_name,
                account_type=account_type,
                institution="Chase",
            )

            if not parsed_rows:
                return {
                    "account_id": str(resolved_id),
                    "account_name": resolved_name,
                    "bank": "chase",
                    "inserted": 0,
                    "skipped": 0,
                    "stale_pending_cleared": 0,
                    "kept_annotated_pending": 0,
                    "snapshots_recorded": 0,
                }

            min_date = min(item["posting_date"] for item in parsed_rows)
            max_date = max(item["posting_date"] for item in parsed_rows)

            inserted = 0
            skipped = 0
            cleared_pending = 0
            kept_annotated_pending = 0
            occurrence_counts: dict[tuple, int] = defaultdict(int)
            new_pending_hashes: set[str] = set()

            for item in parsed_rows:
                # Preserve exact original Chase hash formula so re-imports do not duplicate rows
                base_key = (
                    resolved_id,
                    item["posting_date"],
                    item["details"],
                    item["description"],
                    item["amount_cents"],
                    item["tx_type"],
                    item["check_or_slip"],
                    item["balance_cents"],
                )
                occurrence_counts[base_key] += 1
                import_hash = compute_import_hash([*base_key, occurrence_counts[base_key]])
                item["import_hash"] = import_hash
                if item["status"] == "pending":
                    new_pending_hashes.add(import_hash)

            # Only sweep stale pending rows when the caller confirms this export
            # covers the full date range.
            if clear_stale_pending:
                existing_pending = conn.execute(
                    """
                    SELECT id, import_hash, category, notes, matched_email_id
                    FROM transactions
                    WHERE account_id = ?
                      AND source = 'csv_import'
                      AND status = 'pending'
                      AND posting_date BETWEEN ? AND ?
                    """,
                    (resolved_id, min_date, max_date),
                ).fetchall()

                for pending_row in existing_pending:
                    if pending_row["import_hash"] in new_pending_hashes:
                        continue
                    has_annotation = any(
                        pending_row[col] is not None
                        for col in ("category", "notes", "matched_email_id")
                    )
                    if has_annotation:
                        kept_annotated_pending += 1
                        continue
                    conn.execute("DELETE FROM transactions WHERE id = ?", (pending_row["id"],))
                    cleared_pending += 1

            for item in parsed_rows:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO transactions (
                        account_id, posting_date, details, description,
                        amount_cents, tx_type, balance_cents, check_or_slip,
                        is_internal_transfer, source, status, import_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'csv_import', ?, ?)
                    """,
                    (
                        resolved_id,
                        item["posting_date"],
                        item["details"],
                        item["description"],
                        item["amount_cents"],
                        item["tx_type"],
                        item["balance_cents"],
                        item["check_or_slip"],
                        item["is_internal_transfer"],
                        item["status"],
                        item["import_hash"],
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    skipped += 1

            for as_of_date, balance_cents in daily_balances.items():
                conn.execute(
                    """
                    INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                    VALUES (?, ?, ?, 'csv_import', ?)
                    ON CONFLICT(account_id, as_of, source) DO UPDATE SET
                        balance_cents = excluded.balance_cents,
                        source_ref = excluded.source_ref
                    """,
                    (resolved_id, as_of_date, balance_cents, snapshot_ref),
                )
    finally:
        conn.close()

    return {
        "account_id": str(resolved_id),
        "account_name": resolved_name,
        "bank": "chase",
        "inserted": inserted,
        "skipped": skipped,
        "stale_pending_cleared": cleared_pending,
        "kept_annotated_pending": kept_annotated_pending,
        "snapshots_recorded": len(daily_balances),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a Chase checking or savings CSV into SQLite."
    )
    parser.add_argument("csv_path", type=Path, help="Path to the Chase CSV export file")
    acct_group = parser.add_mutually_exclusive_group(required=True)
    acct_group.add_argument("--account", help='Account label, e.g. "Chase Checking"')
    acct_group.add_argument("--account-id", help="Existing numeric account ID in finance.db")
    parser.add_argument(
        "--type",
        choices=("checking", "savings"),
        help="Account type (required with --account)",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Optional SQLite database path override (defaults to config.DB_PATH)",
    )
    parser.add_argument(
        "--clear-stale-pending",
        action="store_true",
        help=(
            "Remove unannotated pending CSV rows inside this export's date range "
            "that are missing from the CSV. Use only for complete date-range exports."
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print import summary as JSON instead of human-readable text",
    )
    args = parser.parse_args()

    if args.account and not args.type:
        parser.error("--type is required when using --account")

    if args.json:
        with contextlib.redirect_stdout(sys.stderr):
            result = import_csv(
                args.csv_path,
                account_name=args.account,
                account_type=args.type,
                account_id=args.account_id,
                db_path=args.db,
                clear_stale_pending=args.clear_stale_pending,
            )
        print(json.dumps(result, indent=2))
        return

    result = import_csv(
        args.csv_path,
        account_name=args.account,
        account_type=args.type,
        account_id=args.account_id,
        db_path=args.db,
        clear_stale_pending=args.clear_stale_pending,
    )
    if (
        result["inserted"] == 0
        and result["skipped"] == 0
        and result["stale_pending_cleared"] == 0
        and result["kept_annotated_pending"] == 0
    ):
        print("No transaction rows found in CSV.")
    else:
        print(format_import_summary(result, args.csv_path.name))


if __name__ == "__main__":
    main()
