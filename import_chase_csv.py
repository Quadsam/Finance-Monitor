import argparse
import csv
import hashlib
import json
import re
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


def get_or_create_account(conn, name: str, account_type: str) -> int:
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
        "INSERT INTO accounts (name, institution, account_type) VALUES (?, 'Chase', ?)",
        (name, account_type),
    )
    return cur.lastrowid


def compute_import_hash(payload: list) -> str:
    serialized = json.dumps(payload, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def import_csv(csv_path: Path, account_name: str, account_type: str) -> None:
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    init_db()

    parsed_rows = []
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
        print("No transaction rows found in CSV.")
        return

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

    min_date = min(item["posting_date"] for item in parsed_rows)
    max_date = max(item["posting_date"] for item in parsed_rows)

    inserted = 0
    skipped = 0
    cleared_pending = 0
    kept_annotated_pending = 0
    occurrence_counts: dict[tuple, int] = defaultdict(int)

    with get_connection() as conn:
        account_id = get_or_create_account(conn, account_name, account_type)

        new_pending_hashes: set[str] = set()
        for item in parsed_rows:
            base_key = (
                account_id,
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

        # Remove stale unannotated pending rows superseded by this CSV window
        existing_pending = conn.execute(
            """
            SELECT id, import_hash, category, notes, matched_email_id
            FROM transactions
            WHERE account_id = ?
              AND source = 'csv_import'
              AND status = 'pending'
              AND posting_date BETWEEN ? AND ?
            """,
            (account_id, min_date, max_date),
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
                    account_id,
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
                (account_id, as_of_date, balance_cents, csv_path.name),
            )

    summary = (
        f"Imported {csv_path.name} into '{account_name}': "
        f"{inserted} inserted, {skipped} skipped (already present), "
        f"{cleared_pending} stale pending cleared, "
        f"{len(daily_balances)} daily balance snapshot(s) updated."
    )
    if kept_annotated_pending:
        summary += (
            f" Warning: {kept_annotated_pending} stale pending row(s) had "
            "categories, notes, or email links and were kept for manual review."
        )
    print(summary)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import a Chase checking or savings CSV into SQLite.")
    parser.add_argument("csv_path", type=Path, help="Path to the Chase CSV export file")
    parser.add_argument("--account", required=True, help='Account label, e.g. "Chase Checking"')
    parser.add_argument(
        "--type",
        required=True,
        choices=("checking", "savings"),
        help="Account type",
    )
    args = parser.parse_args()
    import_csv(args.csv_path, args.account, args.type)


if __name__ == "__main__":
    main()
