import argparse
import calendar
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from config import DB_PATH
from db import get_connection, init_db

REPO_ROOT = Path(__file__).resolve().parent
REAL_DEFAULT_DB = (REPO_ROOT / "data" / "finance.db").resolve()


def _nth_sunday(year: int, month: int, n: int) -> date:
    first_day = date(year, month, 1)
    days_until_sunday = (6 - first_day.weekday()) % 7
    return first_day + timedelta(days=days_until_sunday + 7 * (n - 1))


def eastern_offset_for_date(d: date) -> str:
    """Return US Eastern UTC offset ('-04:00' or '-05:00') for a given date."""
    dst_start = _nth_sunday(d.year, 3, 2)
    dst_end = _nth_sunday(d.year, 11, 1)
    return "-04:00" if dst_start <= d < dst_end else "-05:00"


def shift_months(base: date, delta_months: int, target_day: int | None = None) -> date:
    month_index = (base.year * 12 + (base.month - 1)) + delta_months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    max_day = calendar.monthrange(year, month)[1]
    day = min(target_day if target_day is not None else base.day, max_day)
    return date(year, month, day)


def make_import_hash(
    seq: int,
    account_key: str,
    posting_date: str,
    description: str,
    amount_cents: int,
    source: str,
) -> str:
    raw = f"seed_demo:{seq}:{source}:{account_key}:{posting_date}:{description}:{amount_cents}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_demo_csv_rows(today: date) -> tuple[list[dict], list[dict]]:
    """Build deterministic posted CSV rows through today - 1 for checking and savings."""
    latest_posted_date = today - timedelta(days=1)
    checking_rows: list[dict] = []
    savings_rows: list[dict] = []

    def add_row(
        bucket: list[dict],
        tx_date: date,
        details: str,
        description: str,
        amount_cents: int,
        tx_type: str,
        category: str | None = None,
        is_internal_transfer: int = 0,
        notes: str | None = None,
        alert_kind: str | None = None,
        alert_tags: list[str] | None = None,
        order_hint: int = 50,
    ) -> None:
        if tx_date > latest_posted_date:
            return
        bucket.append(
            {
                "posting_date": tx_date.isoformat(),
                "details": details,
                "description": description,
                "amount_cents": amount_cents,
                "tx_type": tx_type,
                "category": category,
                "is_internal_transfer": is_internal_transfer,
                "notes": notes,
                "alert_kind": alert_kind,
                "alert_tags": alert_tags,
                "order_hint": order_hint,
            }
        )

    # Biweekly payroll across ~13 months so the current month and 1Y window feel full.
    anchor_payday = today - timedelta(days=6)
    payday = anchor_payday
    while payday >= shift_months(today, -12, 1):
        add_row(
            checking_rows,
            payday,
            "CREDIT",
            "ACME CORP PAYROLL PPD ID: 1234567890",
            168500,
            "ACH_CREDIT",
            category=None,
            alert_kind="direct_deposit",
            order_hint=10,
        )
        payday -= timedelta(days=14)

    # Monthly fixed, recurring, variable, and transfer rows (oldest -> newest).
    for offset in range(-12, 1):
        month_start = shift_months(today, offset, 1)
        is_current = offset == 0

        # Rent (1st)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 1),
            "DEBIT",
            "OAKRIDGE APARTMENTS ACH DEBIT",
            -125000,
            "ACH_DEBIT",
            category="housing",
            order_hint=20,
        )

        # Streaming — Netflix (5th; confirmed bill stored at $15.49 so $17.99 flags an increase)
        netflix_cents = -1799 if offset == 0 else -1549
        add_row(
            checking_rows,
            shift_months(month_start, 0, 5),
            "DEBIT",
            "POS DEBIT NETFLIX.COM 0542",
            netflix_cents,
            "DEBIT_CARD",
            category="entertainment",
            alert_kind="debit_card" if offset >= -2 else None,
        )

        # Coffee Club (10th; pre-dismissed in dismissed_recurring)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 10),
            "DEBIT",
            "POS DEBIT COFFEE CLUB 1019",
            -850,
            "DEBIT_CARD",
            category="dining",
        )

        # Spotify (12th; unconfirmed recurring suggestion for app.js detect())
        add_row(
            checking_rows,
            shift_months(month_start, 0, 12),
            "DEBIT",
            "POS DEBIT SPOTIFY 8841",
            -1199,
            "DEBIT_CARD",
            category="entertainment",
            alert_kind="debit_card" if offset >= -2 else None,
        )

        # Cloud Backup (14th; unconfirmed recurring suggestion with $1.00 recent bump)
        cloud_cents = -1099 if offset >= -1 else -999
        add_row(
            checking_rows,
            shift_months(month_start, 0, 14),
            "DEBIT",
            "POS DEBIT CLOUD BACKUP 3310",
            cloud_cents,
            "DEBIT_CARD",
            category="utilities",
        )

        # Debt-settlement escrow draft (17th; tagged via debt_settlement)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 17),
            "DEBIT",
            "EXAMPLE_SETTLE_CFT",
            -18500,
            "ACH_DEBIT",
            category="debt_settlement",
            alert_kind="transfer_out" if offset >= -2 else None,
            alert_tags=["settlement_draft"] if offset >= -2 else None,
        )

        # Fiber Internet (18th; confirmed recurring bill)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 18),
            "DEBIT",
            "FIBER INTERNET AUTOPAY",
            -6500,
            "ACH_DEBIT",
            category="utilities",
        )

        # Electric Utility (20th; small seasonal variation)
        elec_cents = -(8400 + (abs(offset - 6) * 450))
        add_row(
            checking_rows,
            shift_months(month_start, 0, 20),
            "DEBIT",
            "CITY POWER & LIGHT BILL",
            elec_cents,
            "ACH_DEBIT",
            category="utilities",
        )

        # Auto Insurance (22nd; confirmed recurring bill)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 22),
            "DEBIT",
            "AUTO INSURANCE MONTHLY",
            -11850,
            "ACH_DEBIT",
            category="transport",
        )

        # Monthly checking -> savings transfer (15th; paired single-sided CSV rows)
        xfer_date = shift_months(month_start, 0, 15)
        add_row(
            checking_rows,
            xfer_date,
            "DEBIT",
            "Online Transfer to SAV ...5678",
            -25000,
            "ACCT_XFER",
            category=None,
            is_internal_transfer=1,
            order_hint=80,
        )
        add_row(
            savings_rows,
            xfer_date,
            "CREDIT",
            "Online Transfer from CHK ...1234",
            25000,
            "ACCT_XFER",
            category=None,
            is_internal_transfer=1,
            order_hint=20,
        )

        # Savings interest credit (last day of month)
        last_dom = calendar.monthrange(month_start.year, month_start.month)[1]
        add_row(
            savings_rows,
            date(month_start.year, month_start.month, last_dom),
            "CREDIT",
            "INTEREST PAYMENT",
            45 + (offset + 12) * 3,
            "MISC_CREDIT",
            category=None,
            order_hint=90,
        )

        # Quarterly municipal water/trash bill (every 3 months from current offset)
        if offset % 3 == 0:
            add_row(
                checking_rows,
                shift_months(month_start, 0, 24),
                "DEBIT",
                "MUNICIPAL WATER TRASH",
                -9200,
                "ACH_DEBIT",
                category="utilities",
            )

        # Variable monthly spending (Whole Foods, Shell, Starbucks, Amazon, Target, Health, Travel)
        add_row(
            checking_rows,
            shift_months(month_start, 0, 3),
            "DEBIT",
            "WHOLE FOODS MKT #1024",
            -(11240 + (offset + 12) % 4 * 1150),
            "DEBIT_CARD",
            category="groceries",
            alert_kind="debit_card" if offset >= -1 else None,
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 16),
            "DEBIT",
            "WHOLE FOODS MKT #1024",
            -(9820 + (offset + 12) % 3 * 1430),
            "DEBIT_CARD",
            category="groceries",
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 26),
            "DEBIT",
            "WHOLE FOODS MKT #1024",
            -(8460 + (offset + 12) % 5 * 620),
            "DEBIT_CARD",
            category="groceries",
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 7),
            "DEBIT",
            "SHELL OIL 5742100",
            -(4680 + (offset + 12) % 3 * 510),
            "DEBIT_CARD",
            category="transport",
            alert_kind="debit_card" if offset >= -1 else None,
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 21),
            "DEBIT",
            "SHELL OIL 5742100",
            -(4390 + (offset + 12) % 2 * 480),
            "DEBIT_CARD",
            category="transport",
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 4),
            "DEBIT",
            "STARBUCKS STORE 04218",
            -745,
            "DEBIT_CARD",
            category="dining",
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 11),
            "DEBIT",
            "AMAZON MKTPL*AB12CD34",
            -(6499 + (offset + 12) % 4 * 2100),
            "DEBIT_CARD",
            category="shopping",
            alert_kind="debit_card" if offset >= -1 else None,
        )
        add_row(
            checking_rows,
            shift_months(month_start, 0, 19),
            "DEBIT",
            "TARGET 00018244",
            -(4875 + (offset + 12) % 3 * 1240),
            "DEBIT_CARD",
            category="shopping",
        )

        # Occasional health, dining, travel, other, and uncategorized rows
        if offset % 2 == 0:
            add_row(
                checking_rows,
                shift_months(month_start, 0, 9),
                "DEBIT",
                "CITY PHARMACY #412",
                -2840,
                "DEBIT_CARD",
                category="health",
            )
        if offset in {-9, -5, -1}:
            add_row(
                checking_rows,
                shift_months(month_start, 0, 13),
                "DEBIT",
                "REGIONAL HOTEL GROUP",
                -21400,
                "DEBIT_CARD",
                category="travel",
            )
        if offset in {-6, -3, -1, 0}:
            add_row(
                checking_rows,
                shift_months(month_start, 0, 8),
                "DEBIT",
                f"POS DEBIT CORNER MARKET 0512 {month_start.month:02d}/08",
                -3625,
                "DEBIT_CARD",
                category=None,
            )
        if offset == -2:
            add_row(
                checking_rows,
                shift_months(month_start, 0, 23),
                "DEBIT",
                "LOCAL HARDWARE STORE",
                -4180,
                "DEBIT_CARD",
                category="other",
            )
        if offset == 0 and not is_current:
            continue

    # Guarantee visible current-month variety even when run early in the month (e.g., day 1-3).
    curr_start = shift_months(today, 0, 1)
    if latest_posted_date >= curr_start:
        starter_day_a = min(curr_start, latest_posted_date)
        starter_day_b = min(date(today.year, today.month, min(2, latest_posted_date.day)), latest_posted_date)
        add_row(
            checking_rows,
            starter_day_a,
            "DEBIT",
            "POS DEBIT CORNER MARKET 0512",
            -2790,
            "DEBIT_CARD",
            category=None,
            order_hint=60,
        )
        add_row(
            checking_rows,
            starter_day_b,
            "DEBIT",
            "STARBUCKS STORE 04218",
            -685,
            "DEBIT_CARD",
            category="dining",
            order_hint=65,
        )
        add_row(
            checking_rows,
            starter_day_b,
            "DEBIT",
            "VALLEY BISTRO DINNER",
            -11840,
            "DEBIT_CARD",
            category="dining",
            notes="Pushes demo Dining budget over limit",
            order_hint=70,
        )
        add_row(
            checking_rows,
            starter_day_a,
            "DEBIT",
            "ROCKET MONEY",
            -399,
            "ACH_DEBIT",
            category=None,
            alert_kind="transfer_out",
            order_hint=75,
        )

    checking_rows.sort(key=lambda r: (r["posting_date"], r["order_hint"], r["description"]))
    savings_rows.sort(key=lambda r: (r["posting_date"], r["order_hint"], r["description"]))
    return checking_rows, savings_rows


def _iso_utc(d: date, hour: int, minute: int) -> str:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=timezone.utc).isoformat(
        timespec="seconds"
    )


def _iso_eastern(d: date, hour: int, minute: int) -> str:
    offset = eastern_offset_for_date(d)
    return f"{d.isoformat()}T{hour:02d}:{minute:02d}:00{offset}"


def seed_database(db_path: Path, today: date) -> dict[str, int]:
    init_db(db_path)

    conn = get_connection(db_path)
    seq = 0

    def next_hash(account_key: str, posting_date: str, desc: str, amt: int, source: str) -> str:
        nonlocal seq
        seq += 1
        return make_import_hash(seq, account_key, posting_date, desc, amt, source)

    counts = {
        "accounts": 0,
        "transactions": 0,
        "balance_snapshots": 0,
        "processed_emails": 0,
        "budgets": 0,
        "recurring_bills": 0,
        "dismissed_recurring": 0,
        "settlement_program": 0,
        "enrolled_debts": 0,
        "savings_goals": 0,
        "retirement_snapshots": 0,
    }

    try:
        with conn:
            # 1. Accounts
            cur = conn.execute(
                """
                INSERT INTO accounts (name, institution, account_type)
                VALUES (?, 'Chase', 'checking')
                """,
                ("Chase Checking",),
            )
            checking_id = cur.lastrowid
            cur = conn.execute(
                """
                INSERT INTO accounts (name, institution, account_type)
                VALUES (?, 'Chase', 'savings')
                """,
                ("Chase Savings",),
            )
            savings_id = cur.lastrowid
            counts["accounts"] = 2

            # 2. Posted CSV transactions + exact running balances + daily csv_import snapshots
            checking_rows, savings_rows = build_demo_csv_rows(today)
            linked_alerts: list[tuple[int, dict, str]] = []
            daily_eod_checking: dict[str, int] = {}
            daily_eod_savings: dict[str, int] = {}

            def insert_posted_csv(
                account_id: int,
                account_key: str,
                last4: str,
                opening_cents: int,
                rows: list[dict],
                daily_map: dict[str, int],
            ) -> int:
                running = opening_cents
                for row in rows:
                    running += row["amount_cents"]
                    imp_hash = next_hash(
                        account_key,
                        row["posting_date"],
                        row["description"],
                        row["amount_cents"],
                        "csv_import",
                    )
                    cur = conn.execute(
                        """
                        INSERT INTO transactions (
                            account_id, posting_date, details, description,
                            amount_cents, tx_type, balance_cents, check_or_slip,
                            category, is_internal_transfer, notes, source, status,
                            import_hash, matched_email_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, 'csv_import', 'posted', ?, NULL)
                        """,
                        (
                            account_id,
                            row["posting_date"],
                            row["details"],
                            row["description"],
                            row["amount_cents"],
                            row["tx_type"],
                            running,
                            row["category"],
                            row["is_internal_transfer"],
                            row["notes"],
                            imp_hash,
                        ),
                    )
                    tx_id = cur.lastrowid
                    counts["transactions"] += 1
                    daily_map[row["posting_date"]] = running
                    if row["alert_kind"]:
                        linked_alerts.append((tx_id, row, last4))
                return running

            insert_posted_csv(checking_id, "checking", "1234", 185000, checking_rows, daily_eod_checking)
            insert_posted_csv(savings_id, "savings", "5678", 92000, savings_rows, daily_eod_savings)

            # Record daily csv_import balance snapshots
            for as_of, bal in sorted(daily_eod_checking.items()):
                conn.execute(
                    """
                    INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                    VALUES (?, ?, ?, 'csv_import', 'demo_checking.csv')
                    """,
                    (checking_id, as_of, bal),
                )
                counts["balance_snapshots"] += 1
            for as_of, bal in sorted(daily_eod_savings.items()):
                conn.execute(
                    """
                    INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                    VALUES (?, ?, ?, 'csv_import', 'demo_savings.csv')
                    """,
                    (savings_id, as_of, bal),
                )
                counts["balance_snapshots"] += 1

            # 3. Pending CSV charge (today, blank balance)
            pending_desc = "AMAZON MKTPL*DEMO9981"
            pending_cents = -5429
            conn.execute(
                """
                INSERT INTO transactions (
                    account_id, posting_date, details, description,
                    amount_cents, tx_type, balance_cents, check_or_slip,
                    category, is_internal_transfer, notes, source, status,
                    import_hash
                ) VALUES (?, ?, 'DEBIT', ?, ?, 'DEBIT_CARD', NULL, NULL, 'shopping', 0, NULL, 'csv_import', 'pending', ?)
                """,
                (
                    checking_id,
                    today.isoformat(),
                    pending_desc,
                    pending_cents,
                    next_hash("checking", today.isoformat(), pending_desc, pending_cents, "csv_pending"),
                ),
            )
            counts["transactions"] += 1

            # 4. Unmatched Gmail alert placeholders (1 fresh, 1 aged >= 7 days)
            fresh_alert_date = today - timedelta(days=1)
            aged_alert_date = today - timedelta(days=10)
            placeholder_specs = [
                (
                    "demo_msg_placeholder_fresh",
                    fresh_alert_date,
                    "COFFEE ROASTERS HOLD",
                    -675,
                    "debit_card",
                ),
                (
                    "demo_msg_placeholder_aged",
                    aged_alert_date,
                    "STEAM GAMES PREAUTH",
                    -1499,
                    "debit_card",
                ),
            ]
            placeholder_links: list[tuple[str, date, str, int, str, int]] = []
            for msg_id, alert_d, desc, amt, tx_kind in placeholder_specs:
                cur = conn.execute(
                    """
                    INSERT INTO transactions (
                        account_id, posting_date, details, description,
                        amount_cents, tx_type, balance_cents, check_or_slip,
                        category, is_internal_transfer, notes, source, status,
                        import_hash, matched_email_id
                    ) VALUES (?, ?, 'DEBIT', ?, ?, 'GMAIL_ALERT', NULL, NULL, NULL, 0, NULL, 'gmail_alert', 'pending', ?, ?)
                    """,
                    (
                        checking_id,
                        alert_d.isoformat(),
                        desc,
                        amt,
                        next_hash("checking", alert_d.isoformat(), desc, amt, "gmail_alert"),
                        msg_id,
                    ),
                )
                counts["transactions"] += 1
                placeholder_links.append((msg_id, alert_d, desc, amt, tx_kind, cur.lastrowid))

            # 5. Manual transactions on today (kept after latest csv_import snapshot date)
            manual_exp_desc = "Food Truck Lunch"
            manual_exp_cents = -1425
            conn.execute(
                """
                INSERT INTO transactions (
                    account_id, posting_date, details, description,
                    amount_cents, tx_type, balance_cents, check_or_slip,
                    category, is_internal_transfer, notes, source, status,
                    import_hash
                ) VALUES (?, ?, 'DEBIT', ?, ?, 'MANUAL', NULL, NULL, 'dining', 0, 'Paid via cash card', 'manual', 'posted', ?)
                """,
                (
                    checking_id,
                    today.isoformat(),
                    manual_exp_desc,
                    manual_exp_cents,
                    next_hash("checking", today.isoformat(), manual_exp_desc, manual_exp_cents, "manual"),
                ),
            )
            counts["transactions"] += 1

            manual_xfer_desc = "Manual Reserve Transfer"
            manual_xfer_cents = -10000
            conn.execute(
                """
                INSERT INTO transactions (
                    account_id, posting_date, details, description,
                    amount_cents, tx_type, balance_cents, check_or_slip,
                    category, is_internal_transfer, notes, source, status,
                    import_hash, to_account_id
                ) VALUES (?, ?, 'DEBIT', ?, ?, 'MANUAL', NULL, NULL, NULL, 1, 'Single-row manual transfer', 'manual', 'posted', ?, ?)
                """,
                (
                    checking_id,
                    today.isoformat(),
                    manual_xfer_desc,
                    manual_xfer_cents,
                    next_hash("checking", today.isoformat(), manual_xfer_desc, manual_xfer_cents, "manual"),
                    savings_id,
                ),
            )
            counts["transactions"] += 1

            # 6. Processed Gmail alerts + EOD/available balance snapshots
            email_seq = 0
            for tx_id, row, last4 in linked_alerts:
                email_seq += 1
                msg_id = f"demo_msg_tx_{email_seq:03d}"
                alert_d = date.fromisoformat(row["posting_date"])
                tx_kind = row["alert_kind"]
                if tx_kind == "direct_deposit":
                    subject = f"You have a direct deposit of ${abs(row['amount_cents']) / 100:.2f}"
                    desc = "Direct deposit"
                elif tx_kind == "transfer_out":
                    subject = f"You sent ${abs(row['amount_cents']) / 100:.2f} from account ending in (...{last4})"
                    desc = row["description"]
                else:
                    subject = f"You made a ${abs(row['amount_cents']) / 100:.2f} transaction with {row['description']}"
                    desc = row["description"]

                payload = {
                    "tx_kind": tx_kind,
                    "account_last4": last4,
                    "alert_date": row["posting_date"],
                    "description": desc,
                    "amount_cents": row["amount_cents"],
                }
                if row["alert_tags"]:
                    payload["suggested_category"] = row["category"]
                    payload["tags"] = row["alert_tags"]

                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind,
                        linked_transaction_id, alert_payload_json
                    ) VALUES (?, ?, 'no.reply.alerts@chase.com', ?, 'transaction_alert', ?, ?)
                    """,
                    (
                        msg_id,
                        _iso_utc(alert_d, 14, 15),
                        subject,
                        tx_id,
                        json.dumps(payload, separators=(",", ":")),
                    ),
                )
                conn.execute(
                    "UPDATE transactions SET matched_email_id = ? WHERE id = ?",
                    (msg_id, tx_id),
                )
                counts["processed_emails"] += 1

            for msg_id, alert_d, desc, amt, tx_kind, tx_id in placeholder_links:
                payload = {
                    "tx_kind": tx_kind,
                    "account_last4": "1234",
                    "alert_date": alert_d.isoformat(),
                    "description": desc,
                    "amount_cents": amt,
                }
                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind,
                        linked_transaction_id, alert_payload_json
                    ) VALUES (?, ?, 'no.reply.alerts@chase.com', ?, 'transaction_alert', ?, ?)
                    """,
                    (
                        msg_id,
                        _iso_utc(alert_d, 18, 42),
                        f"You made a ${abs(amt) / 100:.2f} transaction with {desc}",
                        tx_id,
                        json.dumps(payload, separators=(",", ":")),
                    ),
                )
                counts["processed_emails"] += 1

            # EOD balance emails matching the 6 most recent checking CSV snapshot dates
            recent_checking_snaps = sorted(daily_eod_checking.items())[-6:]
            for idx, (as_of, bal_cents) in enumerate(recent_checking_snaps, start=1):
                snap_d = date.fromisoformat(as_of)
                msg_id = f"demo_msg_eod_{idx:03d}"
                payload = {
                    "alert_kind": "eod_balance",
                    "account_last4": "1234",
                    "as_of": as_of,
                    "end_of_day_balance_cents": bal_cents,
                }
                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind, alert_payload_json
                    ) VALUES (?, ?, 'no.reply.alerts@chase.com', ?, 'eod_balance', ?)
                    """,
                    (
                        msg_id,
                        _iso_utc(snap_d + timedelta(days=1), 9, 5),
                        f"Your daily account summary for {snap_d.strftime('%b %d, %Y')}",
                        json.dumps(payload, separators=(",", ":")),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                    VALUES (?, ?, ?, 'email_eod', ?)
                    """,
                    (checking_id, as_of, bal_cents, msg_id),
                )
                counts["processed_emails"] += 1
                counts["balance_snapshots"] += 1

            # Intraday available_balance alerts (current available reflects pending Amazon + hold)
            latest_checking_bal = recent_checking_snaps[-1][1] if recent_checking_snaps else 185000
            avail_now_cents = latest_checking_bal + pending_cents - 675
            avail_specs = [
                (
                    "demo_msg_avail_001",
                    today - timedelta(days=12),
                    13,
                    5,
                    -3840,
                    "avoid_overdraft_fee",
                    "You still have time to avoid overdraft fees",
                    {
                        "overdraft_assist_buffer_cents": 5000,
                        "deposit_cutoff": "11 PM ET [8 PM PT]",
                    },
                ),
                (
                    "demo_msg_avail_002",
                    today,
                    8,
                    3,
                    avail_now_cents,
                    "below_threshold",
                    "Your Chase checking balance is below your alert limit",
                    {"threshold_cents": max(avail_now_cents + 15000, 200000)},
                ),
            ]
            for msg_id, d, hh, mm, bal_cents, subtype, subj, extra in avail_specs:
                as_of_ts = _iso_eastern(d, hh, mm)
                payload = {
                    "alert_kind": "available_balance",
                    "alert_subtype": subtype,
                    "account_last4": "1234",
                    "as_of": as_of_ts,
                    "available_balance_cents": bal_cents,
                    "is_overdrawn": bal_cents < 0,
                    **extra,
                }
                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind, alert_payload_json
                    ) VALUES (?, ?, 'no.reply.alerts@chase.com', ?, 'available_balance', ?)
                    """,
                    (
                        msg_id,
                        _iso_utc(d, hh + 5, mm + 1),
                        subj,
                        json.dumps(payload, separators=(",", ":")),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                    VALUES (?, ?, ?, 'email_available', ?)
                    """,
                    (checking_id, as_of_ts, bal_cents, msg_id),
                )
                counts["processed_emails"] += 1
                counts["balance_snapshots"] += 1

            # Ignored informational emails covering all documented reasons
            ignored_specs = [
                ("demo_msg_ign_001", 2, "Your latest statement is now available", "statement ready notice"),
                ("demo_msg_ign_002", 4, "Your latest statement is now available", "statement ready notice"),
                ("demo_msg_ign_003", 7, "Here's your latest Credit Summary", "credit summary notice"),
                ("demo_msg_ign_004", 9, "You have a new notice on an overdraft or a declined transaction", "overdraft/declined notice"),
                ("demo_msg_ign_005", 13, "You have a past-due balance", "credit-report past-due alert"),
                ("demo_msg_ign_006", 19, "Chase security alert: You signed in with a new device", "new device sign-in alert"),
                ("demo_msg_ign_007", 25, "Reminder: Your data is being shared with Example App", "30-day data-sharing reminder"),
            ]
            for msg_id, days_ago, subj, reason in ignored_specs:
                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind, alert_payload_json
                    ) VALUES (?, ?, 'no.reply.alerts@chase.com', ?, 'ignored', ?)
                    """,
                    (
                        msg_id,
                        _iso_utc(today - timedelta(days=days_ago), 16, 0),
                        subj,
                        json.dumps({"reason": reason}, separators=(",", ":")),
                    ),
                )
                counts["processed_emails"] += 1

            # 7. Budgets (Dining intentionally tight so over-budget styling shows up)
            budget_rows = [
                ("Housing", 130000),
                ("Groceries", 40000),
                ("Dining", 10000),
                ("Transport", 25000),
                ("Shopping", 20000),
                ("Utilities", 30000),
                ("Entertainment", 5000),
            ]
            for cat, target in budget_rows:
                conn.execute(
                    "INSERT INTO budgets (category, target_cents) VALUES (?, ?)",
                    (cat, target),
                )
                counts["budgets"] += 1

            # 8. Confirmed recurring bills (Spotify & Cloud Backup intentionally omitted for detect())
            bill_rows = [
                ("Oakridge Apartments", 125000, shift_months(today, 0, 1).isoformat(), "Monthly", "oakridgeapartments"),
                ("Netflix", 1549, shift_months(today, 0, 5).isoformat(), "Monthly", "netflix"),
                ("Fiber Internet", 6500, shift_months(today, 0, 18).isoformat(), "Monthly", "fiberinternet"),
                ("Auto Insurance", 11850, shift_months(today, 0, 22).isoformat(), "Monthly", "autoinsurance"),
            ]
            for name, amt, due, cycle, detected_key in bill_rows:
                conn.execute(
                    """
                    INSERT INTO recurring_bills (name, amount_cents, due_date, cycle, detected_key)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (name, amt, due, cycle, detected_key),
                )
                counts["recurring_bills"] += 1

            # 9. Dismissed recurring suggestion
            conn.execute(
                "INSERT INTO dismissed_recurring (detected_key) VALUES (?)",
                ("coffeeclub",),
            )
            counts["dismissed_recurring"] = 1

            # 10. Non-Chase tracking tables (purely synthetic demo values)
            conn.execute(
                """
                INSERT INTO settlement_program (
                    provider_name, escrow_balance_cents, monthly_draft_cents,
                    draft_day, monthly_account_fee_cents, settlement_fee_bps
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("Example Settlement Co", 64012, 18500, 17, 995, 2500),
            )
            counts["settlement_program"] = 1

            debt_rows = [
                ("Example Card A", 420000, 448500, "enrolled", None, None, None, None, "Demo active account"),
                ("Example Card B", 285000, 299200, "negotiating", None, None, None, None, "Awaiting counter-offer"),
                (
                    "Example Personal Loan",
                    310000,
                    124000,
                    "settled_active",
                    155000,
                    77500,
                    shift_months(today, -2, 12).isoformat(),
                    155000,
                    "Demo settled row (>= $600 forgiven for 1099-C tracking)",
                ),
            ]
            for row in debt_rows:
                conn.execute(
                    """
                    INSERT INTO enrolled_debts (
                        creditor_name, original_enrolled_cents, current_reported_cents,
                        status, negotiated_settlement_cents, program_fee_cents,
                        settled_date, forgiven_cents, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
                counts["enrolled_debts"] += 1

            goal_rows = [
                ("Emergency Fund", "emergency_fund", 200000, 115000, shift_months(today, 9, 1).isoformat(), 1),
                ("Laptop Upgrade", "goal", 120000, 42000, shift_months(today, 6, 15).isoformat(), 2),
            ]
            for row in goal_rows:
                conn.execute(
                    """
                    INSERT INTO savings_goals (
                        name, goal_type, target_cents, current_cents, target_date, priority
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
                counts["savings_goals"] += 1

            ret_rows = [
                ("401(k)", shift_months(today, -3, 1).isoformat(), 342000, 600, 400, "Demo Q-3 snapshot"),
                ("401(k)", shift_months(today, -2, 1).isoformat(), 389500, 600, 400, "Demo Q-2 snapshot"),
                ("401(k)", shift_months(today, -1, 1).isoformat(), 436200, 600, 400, "Demo prior-month snapshot"),
                ("401(k)", today.isoformat(), 487550, 600, 400, "Demo latest snapshot"),
            ]
            for row in ret_rows:
                conn.execute(
                    """
                    INSERT INTO retirement_snapshots (
                        account_name, as_of_date, balance_cents,
                        contribution_bps, employer_match_cap_bps, notes
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
                counts["retirement_snapshots"] += 1
    finally:
        conn.close()

    return counts


def has_existing_data(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    conn = get_connection(db_path)
    try:
        tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        for tbl in ("accounts", "transactions", "processed_emails"):
            if tbl in tables:
                if conn.execute(f'SELECT 1 FROM "{tbl}" LIMIT 1').fetchone():
                    return True
        return False
    finally:
        conn.close()


def remove_sqlite_files(db_path: Path) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        p = db_path.with_name(f"{db_path.name}{suffix}")
        p.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a synthetic demo SQLite database for frontend development."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DB_PATH,
        help=f"Target database path (defaults to FINANCE_DATA_DIR/finance.db: {DB_PATH})",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and recreate the target demo database before seeding.",
    )
    parser.add_argument(
        "--today",
        type=str,
        default=None,
        help="Anchor date in ISO YYYY-MM-DD format (default: today).",
    )
    parser.add_argument(
        "--allow-default-db",
        action="store_true",
        help="Override the safety guard blocking writes to the repo's default data/finance.db.",
    )
    args = parser.parse_args()

    target_db = args.db.resolve()
    env_data_dir = os.environ.get("FINANCE_DATA_DIR")
    if (
        target_db == REAL_DEFAULT_DB
        and not env_data_dir
        and not args.allow_default_db
    ):
        print(
            "Refusing to seed into the default data/finance.db without --allow-default-db.\n"
            "Point FINANCE_DATA_DIR at a demo folder or pass --db instead:\n"
            "  PowerShell : $env:FINANCE_DATA_DIR='./demo_data'; python seed_demo.py\n"
            "  CMD        : set FINANCE_DATA_DIR=demo_data && python seed_demo.py\n"
            "  Linux/macOS: FINANCE_DATA_DIR=./demo_data python seed_demo.py",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        anchor_today = date.fromisoformat(args.today) if args.today else date.today()
    except ValueError:
        print(f"Invalid --today value '{args.today}'. Expected YYYY-MM-DD.", file=sys.stderr)
        sys.exit(1)

    if args.reset:
        remove_sqlite_files(target_db)
    elif has_existing_data(target_db):
        print(
            f"Database already contains data: {target_db}\n"
            "Pass --reset to wipe and regenerate the demo database.",
            file=sys.stderr,
        )
        sys.exit(1)

    counts = seed_database(target_db, anchor_today)
    print(f"Seeded demo database (anchored to {anchor_today.isoformat()}): {target_db}")
    for key, val in counts.items():
        print(f"  {key:<22}: {val}")


if __name__ == "__main__":
    main()
