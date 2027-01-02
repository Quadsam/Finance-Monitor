import argparse
import contextlib
import csv
import io
import json
import re
import sys
import tempfile
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from db import get_connection, init_db
from import_chase_csv import (
    REQUIRED_COLUMNS as CHASE_REQUIRED_COLUMNS,
    compute_import_hash,
    format_import_summary,
    import_csv as import_chase_csv,
    normalize_description,
    resolve_account,
)

MAX_CSV_BYTES = 5_000_000

DESERET_FIRST_REQUIRED_COLUMNS = {
    "Transaction ID",
    "Posting Date",
    "Effective Date",
    "Transaction Type",
    "Posting Status",
    "Amount",
    "Check Number",
    "Reference Number",
    "Description",
    "Transaction Category",
    "Type",
    "Balance",
    "Memo",
    "Extended Description",
}

DESERET_TRANSFER_RE = re.compile(
    r"\b(?:transfer|xfer)\s+(?:to|from)\s+(?:chk|sav|checking|savings)\b",
    re.IGNORECASE,
)

# Conservative bank-category mapping -> SQLite lowercase categories from API.md.
# Unlisted categories stay NULL (UI renders positive inflows as "Income", outflows as "Uncategorized").
DESERET_CATEGORY_MAP: dict[str, str | None] = {
    "food & dining": "dining",
    "dining": "dining",
    "restaurants": "dining",
    "fast food": "dining",
    "coffee shops": "dining",
    "groceries": "groceries",
    "housing": "housing",
    "rent": "housing",
    "mortgage": "housing",
    "utilities": "utilities",
    "bills & utilities": "utilities",
    "internet": "utilities",
    "phone": "utilities",
    "transport": "transport",
    "transportation": "transport",
    "auto & transport": "transport",
    "gas & fuel": "transport",
    "shopping": "shopping",
    "retail": "shopping",
    "entertainment": "entertainment",
    "subscriptions": "entertainment",
    "health": "health",
    "healthcare": "health",
    "health & fitness": "health",
    "medical": "health",
    "travel": "travel",
    "lodging": "travel",
    "fees & charges": "other",
    "other": "other",
    "deposits": None,
    "interest income": None,
    "income": None,
}

DESERET_TRANSFER_CATEGORIES = {"transfer", "transfers"}


def _sanitize_filename(filename: str | None, fallback: str = "upload.csv") -> str:
    cleaned = Path((filename or fallback).replace("\\", "/")).name.strip()
    return cleaned or fallback


def parse_exact_cents(
    raw: str,
    field_name: str,
    row_num: int,
    allow_blank: bool = False,
) -> int | None:
    """Parse decimal strings (including 5-decimal Deseret First amounts) without silent rounding."""
    cleaned = raw.strip().replace(",", "").replace("$", "")
    if not cleaned:
        if allow_blank:
            return None
        raise ValueError(f"Row {row_num}: missing required monetary value in '{field_name}'")
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Row {row_num}: invalid amount '{raw}' in '{field_name}'") from exc

    scaled = value * 100
    if scaled != scaled.to_integral_value():
        raise ValueError(
            f"Row {row_num}: sub-cent precision not supported in '{field_name}': '{raw}'"
        )
    return int(scaled)


def parse_date_flexible(raw: str, row_num: int) -> str:
    cleaned = raw.strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Row {row_num}: expected MM/DD/YYYY or YYYY-MM-DD date, got '{raw}'")


def detect_bank_headers(fieldnames: list[str] | None) -> str:
    if not fieldnames:
        raise ValueError("CSV file has no header row.")
    headers = {h.strip() for h in fieldnames if h is not None}
    if DESERET_FIRST_REQUIRED_COLUMNS <= headers:
        return "deseret_first"
    if CHASE_REQUIRED_COLUMNS <= headers:
        return "chase"
    raise ValueError(
        "Unrecognized CSV header format. Expected a Chase or Deseret First export."
    )


def detect_bank(csv_path: Path) -> str:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
    return detect_bank_headers(header)


def detect_bank_from_text(csv_text: str) -> str:
    text = csv_text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    return detect_bank_headers(header)


def map_deseret_category(bank_category: str, description: str) -> tuple[str | None, int]:
    """Return (sqlite_category, is_internal_transfer) for a Deseret First row."""
    cat_key = re.sub(r"\s+", " ", bank_category).strip().lower()
    if cat_key in DESERET_TRANSFER_CATEGORIES or DESERET_TRANSFER_RE.search(description):
        return None, 1
    return DESERET_CATEGORY_MAP.get(cat_key), 0


def _deseret_row_priority(item: dict) -> tuple[int, int]:
    """Prefer posted rows over pending rows, then rows that include a running balance."""
    return (
        1 if item["status"] == "posted" else 0,
        1 if item["balance_cents"] is not None else 0,
    )


def deduplicate_deseret_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Collapse duplicate non-empty Transaction IDs within one export, keeping the best row at its original position."""
    keep = [True] * len(rows)
    best_index_by_tx_id: dict[str, int] = {}
    duplicates = 0

    for idx, item in enumerate(rows):
        tx_id = item["transaction_id"]
        if not tx_id:
            continue
        prev_idx = best_index_by_tx_id.get(tx_id)
        if prev_idx is None:
            best_index_by_tx_id[tx_id] = idx
            continue
        duplicates += 1
        if _deseret_row_priority(item) > _deseret_row_priority(rows[prev_idx]):
            keep[prev_idx] = False
            best_index_by_tx_id[tx_id] = idx
        else:
            keep[idx] = False

    deduped = [item for idx, item in enumerate(rows) if keep[idx]]
    return deduped, duplicates


def parse_deseret_first_csv(csv_path: Path) -> tuple[list[dict], dict[str, int], int]:
    """Parse a Deseret First checking/savings CSV into deduplicated rows, daily posted balances, and in-file duplicate count."""
    parsed_rows: list[dict] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV file has no header row.")

        headers = {h.strip() for h in reader.fieldnames if h is not None}
        missing = DESERET_FIRST_REQUIRED_COLUMNS - headers
        if missing:
            raise ValueError(
                f"CSV is missing expected Deseret First column(s): {', '.join(sorted(missing))}"
            )

        for row_num, raw_row in enumerate(reader, start=2):
            row = {k.strip(): (v or "").strip() for k, v in raw_row.items() if k is not None}
            if not any(row.values()):
                continue

            amount_cents = parse_exact_cents(row["Amount"], "Amount", row_num, allow_blank=False)
            balance_cents = parse_exact_cents(row["Balance"], "Balance", row_num, allow_blank=True)

            posting_status_raw = row["Posting Status"].lower()
            is_posted = posting_status_raw == "posted" or (
                not posting_status_raw and balance_cents is not None
            )
            status = "posted" if is_posted else "pending"

            date_raw = row["Posting Date"] or (row["Effective Date"] if not is_posted else "")
            if not date_raw:
                raise ValueError(f"Row {row_num}: missing Posting Date")
            posting_date = parse_date_flexible(date_raw, row_num)

            short_desc = normalize_description(row["Description"])
            ext_desc = normalize_description(row["Extended Description"])
            description = ext_desc if len(ext_desc) > len(short_desc) else (short_desc or ext_desc)
            if not description:
                raise ValueError(f"Row {row_num}: missing Description")

            category, is_internal_transfer = map_deseret_category(
                row["Transaction Category"], description
            )
            memo = normalize_description(row["Memo"]) or None
            check_number = row["Check Number"] or None
            transaction_id = row["Transaction ID"]

            parsed_rows.append(
                {
                    "transaction_id": transaction_id,
                    "posting_date": posting_date,
                    "details": row["Transaction Type"] or None,
                    "description": description,
                    "amount_cents": amount_cents,
                    "tx_type": row["Type"] or None,
                    "balance_cents": balance_cents,
                    "check_or_slip": check_number,
                    "category": category,
                    "is_internal_transfer": is_internal_transfer,
                    "notes": memo,
                    "status": status,
                }
            )

    if not parsed_rows:
        return [], {}, 0

    deduped_rows, in_file_duplicates = deduplicate_deseret_rows(parsed_rows)

    first_date = deduped_rows[0]["posting_date"]
    last_date = deduped_rows[-1]["posting_date"]
    newest_first = first_date >= last_date

    daily_balances: dict[str, int] = {}
    for item in deduped_rows:
        # Exclude pending rows from posted balance snapshots even if Balance is populated
        if item["status"] != "posted" or item["balance_cents"] is None:
            continue
        dt = item["posting_date"]
        if newest_first:
            daily_balances.setdefault(dt, item["balance_cents"])
        else:
            daily_balances[dt] = item["balance_cents"]

    return deduped_rows, daily_balances, in_file_duplicates


def import_deseret_first_csv(
    csv_path: Path | str,
    account_name: str | None = None,
    account_type: str | None = None,
    *,
    account_id: int | str | None = None,
    db_path: Path | str | None = None,
    source_ref: str | None = None,
    clear_stale_pending: bool = False,
) -> dict[str, object]:
    """Import a Deseret First CSV into SQLite and return a structured summary dict.

    Same-Transaction-ID pending -> posted promotions run safely even on partial
    exports. Range-based stale pending cleanup is opt-in via
    clear_stale_pending=True.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    target_db = Path(db_path) if db_path is not None else None
    if target_db is not None:
        init_db(target_db)
    else:
        init_db()

    snapshot_ref = _sanitize_filename(source_ref, fallback=path.name)
    parsed_rows, daily_balances, in_file_duplicates = parse_deseret_first_csv(path)

    conn = get_connection(target_db) if target_db is not None else get_connection()
    try:
        with conn:
            resolved_id, resolved_name = resolve_account(
                conn,
                account_id=account_id,
                account_name=account_name,
                account_type=account_type,
                institution="Deseret First",
            )

            if not parsed_rows:
                return {
                    "account_id": str(resolved_id),
                    "account_name": resolved_name,
                    "bank": "deseret_first",
                    "inserted": 0,
                    "skipped": 0,
                    "stale_pending_cleared": 0,
                    "kept_annotated_pending": 0,
                    "snapshots_recorded": 0,
                }

            min_date = min(item["posting_date"] for item in parsed_rows)
            max_date = max(item["posting_date"] for item in parsed_rows)

            inserted = 0
            skipped = in_file_duplicates
            cleared_pending = 0
            kept_annotated_pending = 0
            occurrence_counts: dict[tuple, int] = defaultdict(int)
            new_pending_hashes: set[str] = set()
            promoted_hashes: set[str] = set()

            for item in parsed_rows:
                tx_id = item["transaction_id"]
                if tx_id:
                    # Transaction ID is unique per account; Reference Number is NOT unique across accounts.
                    import_hash = compute_import_hash(["deseret_first", resolved_id, tx_id])
                else:
                    base_key = (
                        "deseret_first_fallback",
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

            # Promote existing pending rows in-place when Deseret First reuses the same Transaction ID
            for item in parsed_rows:
                if item["status"] != "posted":
                    continue
                existing = conn.execute(
                    """
                    SELECT id, status
                    FROM transactions
                    WHERE import_hash = ? AND account_id = ?
                    """,
                    (item["import_hash"], resolved_id),
                ).fetchone()
                if existing and existing["status"] == "pending":
                    conn.execute(
                        """
                        UPDATE transactions
                        SET posting_date = ?,
                            details = ?,
                            description = ?,
                            amount_cents = ?,
                            tx_type = ?,
                            balance_cents = ?,
                            check_or_slip = ?,
                            category = COALESCE(category, ?),
                            is_internal_transfer = ?,
                            notes = COALESCE(notes, ?),
                            status = 'posted'
                        WHERE id = ?
                        """,
                        (
                            item["posting_date"],
                            item["details"],
                            item["description"],
                            item["amount_cents"],
                            item["tx_type"],
                            item["balance_cents"],
                            item["check_or_slip"],
                            item["category"],
                            item["is_internal_transfer"],
                            item["notes"],
                            existing["id"],
                        ),
                    )
                    promoted_hashes.add(item["import_hash"])
                    cleared_pending += 1
                    inserted += 1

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
                if item["import_hash"] in promoted_hashes:
                    continue
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO transactions (
                        account_id, posting_date, details, description,
                        amount_cents, tx_type, balance_cents, check_or_slip,
                        category, is_internal_transfer, notes, source, status, import_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'csv_import', ?, ?)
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
                        item["category"],
                        item["is_internal_transfer"],
                        item["notes"],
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
        "bank": "deseret_first",
        "inserted": inserted,
        "skipped": skipped,
        "stale_pending_cleared": cleared_pending,
        "kept_annotated_pending": kept_annotated_pending,
        "snapshots_recorded": len(daily_balances),
    }


def import_csv_file(
    csv_path: Path | str,
    *,
    account_id: int | str | None = None,
    account_name: str | None = None,
    account_type: str | None = None,
    db_path: Path | str | None = None,
    source_ref: str | None = None,
    bank: str = "auto",
    clear_stale_pending: bool = False,
) -> dict[str, object]:
    """Auto-detect Chase vs. Deseret First CSV and dispatch to the matching importer."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    chosen_bank = detect_bank(path) if bank == "auto" else bank
    if chosen_bank == "chase":
        return import_chase_csv(
            path,
            account_name=account_name,
            account_type=account_type,
            account_id=account_id,
            db_path=db_path,
            source_ref=source_ref,
            clear_stale_pending=clear_stale_pending,
        )
    if chosen_bank == "deseret_first":
        return import_deseret_first_csv(
            path,
            account_name=account_name,
            account_type=account_type,
            account_id=account_id,
            db_path=db_path,
            source_ref=source_ref,
            clear_stale_pending=clear_stale_pending,
        )
    raise ValueError(
        f"Unsupported bank format '{chosen_bank}'. Expected 'auto', 'chase', or 'deseret_first'."
    )


def import_csv_text(
    csv_text: str,
    *,
    account_id: int | str,
    filename: str = "upload.csv",
    db_path: Path | str | None = None,
    bank: str = "auto",
    clear_stale_pending: bool = False,
) -> dict[str, object]:
    """Import raw CSV text (e.g., from POST /api/import-csv) via a temporary file cleaned up in finally."""
    encoded_size = len(csv_text.encode("utf-8"))
    if encoded_size == 0:
        raise ValueError("CSV payload is empty.")
    if encoded_size > MAX_CSV_BYTES:
        raise ValueError(f"CSV payload exceeds {MAX_CSV_BYTES:,} byte limit.")

    safe_name = _sanitize_filename(filename, fallback="upload.csv")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            suffix=".csv",
            delete=False,
        ) as tmp:
            tmp.write(csv_text)
            tmp_path = Path(tmp.name)

        return import_csv_file(
            tmp_path,
            account_id=account_id,
            db_path=db_path,
            source_ref=safe_name,
            bank=bank,
            clear_stale_pending=clear_stale_pending,
        )
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a Chase or Deseret First checking/savings CSV into SQLite."
    )
    parser.add_argument("csv_path", type=Path, help="Path to the CSV export file")
    acct_group = parser.add_mutually_exclusive_group(required=True)
    acct_group.add_argument("--account", help='Account label, e.g. "Deseret First Checking"')
    acct_group.add_argument("--account-id", help="Existing numeric account ID in finance.db")
    parser.add_argument(
        "--type",
        choices=("checking", "savings"),
        help="Account type (required with --account)",
    )
    parser.add_argument(
        "--bank",
        choices=("auto", "chase", "deseret_first"),
        default="auto",
        help="CSV bank format (default: auto)",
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
            result = import_csv_file(
                args.csv_path,
                account_name=args.account,
                account_type=args.type,
                account_id=args.account_id,
                db_path=args.db,
                bank=args.bank,
                clear_stale_pending=args.clear_stale_pending,
            )
        print(json.dumps(result, indent=2))
        return

    result = import_csv_file(
        args.csv_path,
        account_name=args.account,
        account_type=args.type,
        account_id=args.account_id,
        db_path=args.db,
        bank=args.bank,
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
