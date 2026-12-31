import argparse
import base64
import hashlib
import json
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from difflib import SequenceMatcher
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import (
    CHASE_ACCOUNT_LAST4,
    CHASE_ALERT_SENDER,
    GMAIL_LABEL,
    SECRETS_DIR,
)
from db import get_connection, init_db

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
CREDENTIALS_FILE = SECRETS_DIR / "credentials.json"
TOKEN_FILE = SECRETS_DIR / "token.json"
ACCOUNTS_MAP_FILE = SECRETS_DIR / "accounts.json"
TAGS_FILE = SECRETS_DIR / "tags.json"

DEBIT_HEADLINE_RE = re.compile(
    r"you made a debit card transaction of\s+\$?([\d,]+\.\d{2})\s+with\s+(.+)",
    re.IGNORECASE,
)
DAILY_SUMMARY_RE = re.compile(
    r"account summary for\s+(?:[A-Za-z]+,\s+)?([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})",
    re.IGNORECASE,
)
BELOW_LIMIT_RE = re.compile(
    r"available balance is below your\s+(\$?\s*[\d,]+\.\d{2})\s+limit",
    re.IGNORECASE,
)
OVERDRAWN_RE = re.compile(r"\byour account is overdrawn\b", re.IGNORECASE)
AVOID_OVERDRAFT_RE = re.compile(
    r"\byou still have time to avoid overdraft fees\b",
    re.IGNORECASE,
)
OVERDRAFT_BUFFER_RE = re.compile(
    r"overdrawn by\s+\$?\s*([\d,]+(?:\.\d{2})?)\s+or less",
    re.IGNORECASE,
)
OVERDRAFT_CUTOFF_RE = re.compile(
    r"you have until\s+([^)\n]+?)\s+to make a deposit or transfer",
    re.IGNORECASE,
)
REMINDER_30DAY_BADGE_RE = re.compile(r"\b30\s+day\s+reminder\b", re.IGNORECASE)
REMINDER_30DAY_BODY_RE = re.compile(r"you connected .+ 30 days ago", re.IGNORECASE)
OVERDRAFT_NOTICE_RE = re.compile(
    r"review your new overdraft or declined transaction notice",
    re.IGNORECASE,
)
PAST_DUE_BODY_RE = re.compile(r"\bbalance past due\b", re.IGNORECASE)

STATEMENT_READY_RE = re.compile(
    r"review your latest deposit statement",
    re.IGNORECASE,
)
CREDIT_SUMMARY_RE = re.compile(
    r"your new credit score is here",
    re.IGNORECASE,
)
CREDIT_SUMMARY_SUBJ_RE = re.compile(
    r"^here['\u2019]s your latest credit summary\b",
    re.IGNORECASE,
)
NEW_DEVICE_ALERT_RE = re.compile(
    r"signed in with a new device",
    re.IGNORECASE,
)

ACCOUNT_LAST4_RE = re.compile(r"\([.\u2026\s]*([A-Za-z0-9]{4})\s*\)")
SIGNED_AMOUNT_RE = re.compile(
    r"^\s*(?P<paren>\()?\s*(?P<sign1>[-+\u2212])?\s*\$?\s*(?P<sign2>[-+\u2212])?\s*"
    r"(?P<digits>[\d,]+\.\d{2})\s*(?P<paren_end>\))?\s*$"
)
MADE_ON_RE = re.compile(
    r"^([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})(?:\s+at\s+(\d{1,2}:\d{2}\s*[AP]M))?(?:\s+([A-Z]{2,4}))?$",
    re.IGNORECASE,
)

MERCHANT_NOISE_WORDS = {
    "POS",
    "DEBIT",
    "CREDIT",
    "CARD",
    "PURCHASE",
    "RECURRING",
    "PAYMENT",
    "PAYMENTS",
    "PMTS",
    "PMT",
    "VISA",
    "CHECKCARD",
    "AUTH",
    "DATE",
    "PENDING",
    "INC",
    "LLC",
    "CO",
    "COM",
    "THE",
    "AND",
    "OF",
    "AT",
}

ALERT_MATCH_DAYS_BEFORE = 1
ALERT_MATCH_DAYS_AFTER = 7
MIN_MERCHANT_SCORE = 0.35

DIRECT_DEPOSIT_HEADLINE_RE = re.compile(
    r"you have a direct deposit of\s+\$?([\d,]+\.\d{2})\b",
    re.IGNORECASE,
)
DIRECT_DEPOSIT_HINT_RE = re.compile(
    r"\b(payroll|direct\s*dep|dir\s*dep|ppd|ach)\b",
    re.IGNORECASE,
)

DEPOSIT_MATCH_DAYS_BEFORE = 2
DEPOSIT_MATCH_DAYS_AFTER = 3

TRANSFER_HEADLINE_RE = re.compile(
    r"you sent\s+\$?([\d,]+\.\d{2})\s+to\s+(.+)",
    re.IGNORECASE,
)
TRANSFER_MATCH_DAYS_BEFORE = 2
TRANSFER_MATCH_DAYS_AFTER = 7

# Gmail API retry / pacing settings
# Standard per-user quota is 6,000 units/min; messages.get(format="full") costs 60 units
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}
RETRYABLE_403_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}
MAX_API_RETRIES = 6
BASE_BACKOFF_SECONDS = 2.0
MAX_BACKOFF_SECONDS = 64.0
MAX_RETRY_AFTER_SECONDS = 120.0
DEFAULT_FETCH_DELAY_SECONDS = 0.65

class ChaseAlertHTMLParser(HTMLParser):
    """Extract visible lines, 2-column key/value pairs, and 3-column bullet rows."""

    IGNORED_TAGS = {"style", "script", "head", "title"}
    BLOCK_TAGS = {"tr", "br", "p", "div", "td", "th", "h1", "h2", "h3", "li"}
    BULLET_MARKERS = {"•", "·", "-", "*"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self._row_stack: list[list[str]] = []
        self._cell_stack: list[list[str]] = []
        self._text_parts: list[str] = []
        self.kv_pairs: list[tuple[str, str]] = []
        self.table_rows: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in self.IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth > 0:
            return
        if t in self.BLOCK_TAGS:
            self._text_parts.append("\n")
        if t == "tr":
            self._row_stack.append([])
        elif t in {"td", "th"}:
            self._cell_stack.append([])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.IGNORED_TAGS:
            if self._ignore_depth > 0:
                self._ignore_depth -= 1
            return
        if self._ignore_depth > 0:
            return
        if t in {"td", "th"} and self._cell_stack:
            cell_text = re.sub(r"\s+", " ", "".join(self._cell_stack.pop())).strip()
            if self._row_stack:
                self._row_stack[-1].append(cell_text)
        elif t == "tr" and self._row_stack:
            row_cells = self._row_stack.pop()
            if len(row_cells) == 2 and all(row_cells):
                self.kv_pairs.append((row_cells[0], row_cells[1]))
                self.table_rows.append(("kv", row_cells[0], row_cells[1]))
            elif (
                len(row_cells) == 3
                and row_cells[0] in self.BULLET_MARKERS
                and row_cells[1]
                and row_cells[2]
            ):
                self.table_rows.append(("bullet", row_cells[1], row_cells[2]))
        if t in self.BLOCK_TAGS:
            self._text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        self._text_parts.append(data)
        if self._cell_stack:
            self._cell_stack[-1].append(data)

    def get_lines(self) -> list[str]:
        raw = "".join(self._text_parts)
        lines = []
        for line in raw.splitlines():
            cleaned = re.sub(r"\s+", " ", line).strip()
            if cleaned:
                lines.append(cleaned)
        return lines


def load_account_last4_map() -> dict[str, str]:
    mapping = {k.upper(): v for k, v in CHASE_ACCOUNT_LAST4.items()}
    if ACCOUNTS_MAP_FILE.exists():
        raw = json.loads(ACCOUNTS_MAP_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{ACCOUNTS_MAP_FILE} must contain a JSON object.")
        for k, v in raw.items():
            mapping[str(k).strip().upper()] = str(v).strip()
    return mapping


def load_tag_rules() -> dict[str, dict]:
    """Load optional gitignored pattern -> {category, tags} rules from secrets/tags.json."""
    if not TAGS_FILE.exists():
        return {}
    raw = json.loads(TAGS_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{TAGS_FILE} must contain a JSON object.")

    rules: dict[str, dict] = {}
    for pattern, spec in raw.items():
        pat = str(pattern).strip().upper()
        if not pat or not isinstance(spec, dict):
            continue
        category = spec.get("category")
        if category is not None:
            category = str(category).strip() or None
        tags_raw = spec.get("tags")
        if tags_raw is None and spec.get("tag") is not None:
            tags_raw = [spec["tag"]]
        tags: list[str] = []
        if isinstance(tags_raw, list):
            for t in tags_raw:
                cleaned = str(t).strip()
                if cleaned and cleaned not in tags:
                    tags.append(cleaned)
        rules[pat] = {"category": category, "tags": tags}
    return rules


def match_tag_rules(text: str, tag_rules: dict[str, dict]) -> tuple[str | None, list[str]]:
    if not text or not tag_rules:
        return None, []
    upper = text.upper()
    matched_category: str | None = None
    matched_tags: list[str] = []
    for pattern, rule in tag_rules.items():
        if pattern in upper:
            if matched_category is None and rule.get("category"):
                matched_category = rule["category"]
            for tag in rule.get("tags", []):
                if tag not in matched_tags:
                    matched_tags.append(tag)
    return matched_category, matched_tags


def get_gmail_service():
    if not CREDENTIALS_FILE.exists():
        raise FileNotFoundError(f"OAuth credentials not found: {CREDENTIALS_FILE}")

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                print("Gmail refresh token expired or revoked; opening browser login...")
                creds = None

        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)

        SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds)


def decode_part_data(part: dict) -> str:
    body_data = part.get("body", {}).get("data")
    if not body_data:
        return ""
    raw_bytes = base64.urlsafe_b64decode(body_data)
    charset = "utf-8"
    for hdr in part.get("headers", []):
        if hdr.get("name", "").lower() == "content-type":
            m = re.search(r'charset=["\']?([^;"\'\s]+)', hdr.get("value", ""), re.I)
            if m:
                charset = m.group(1)
            break
    return raw_bytes.decode(charset, errors="replace")


def extract_body_parts(payload: dict) -> tuple[str, str]:
    """Return (html_body, plain_body) by walking MIME parts recursively."""
    html_parts: list[str] = []
    plain_parts: list[str] = []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "").lower()
        subparts = part.get("parts")
        if subparts:
            for sub in subparts:
                walk(sub)
            return
        if mime == "text/html":
            html_parts.append(decode_part_data(part))
        elif mime == "text/plain":
            plain_parts.append(decode_part_data(part))

    walk(payload)
    return "\n".join(html_parts), "\n".join(plain_parts)


def get_header_values(headers: list[dict], target_name: str) -> list[str]:
    low = target_name.lower()
    return [h.get("value", "") for h in headers if h.get("name", "").lower() == low]


def parse_received_at(date_header: str) -> str:
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            pass
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def verify_chase_auth(headers: list[dict]) -> tuple[bool, str]:
    from_values = get_header_values(headers, "From")
    if not from_values:
        return False, "missing From header"

    _, sender_addr = parseaddr(from_values[0])
    if sender_addr.lower() != CHASE_ALERT_SENDER.lower():
        return False, f"unexpected sender address: {sender_addr or from_values[0]}"

    auth_headers = get_header_values(headers, "Authentication-Results")
    if not auth_headers:
        return False, "missing Authentication-Results header"

    preferred = [h for h in auth_headers if "mx.google.com" in h.lower()]
    header_text = " ; ".join(preferred or auth_headers)

    if re.search(r"\bdmarc=fail\b", header_text, re.I):
        return False, "DMARC failed"

    dmarc_pass_chase = bool(
        re.search(r"\bdmarc=pass\b", header_text, re.I)
        and re.search(r"header\.from=(?:[\w.-]+\.)?chase\.com\b", header_text, re.I)
    )
    dkim_pass_chase = bool(
        re.search(r"\bdkim=pass\b", header_text, re.I)
        and re.search(
            r"header\.(?:d=|i=@)(?:[\w.-]+\.)?chase\.com\b", header_text, re.I
        )
    )
    spf_pass_chase = bool(
        re.search(r"\bspf=pass\b", header_text, re.I)
        and not re.search(r"\bdkim=fail\b", header_text, re.I)
        and re.search(r"(?:[\w.-]+\.)?chase\.com\b", header_text, re.I)
    )

    if dmarc_pass_chase:
        return True, "DMARC pass (chase.com)"
    if dkim_pass_chase:
        return True, "DKIM pass (chase.com)"
    if spf_pass_chase:
        return True, "SPF pass (chase.com)"
    return False, "no trusted SPF/DKIM/DMARC pass for chase.com"


def signed_amount_str_to_cents(raw: str) -> int | None:
    if not raw:
        return None
    m = SIGNED_AMOUNT_RE.match(raw)
    if not m:
        return None
    paren = m.group("paren")
    paren_end = m.group("paren_end")
    if bool(paren) != bool(paren_end):
        return None
    sign1 = m.group("sign1")
    sign2 = m.group("sign2")
    if sign1 and sign2:
        return None

    try:
        dec = Decimal(m.group("digits").replace(",", ""))
    except InvalidOperation:
        return None
    cents = int((dec * 100).to_integral_value(rounding=ROUND_HALF_UP))
    sign = sign1 or sign2
    if paren or sign in {"-", "\u2212"}:
        cents = -cents
    return cents


def _nth_sunday(year: int, month: int, n: int) -> date:
    first_day = date(year, month, 1)
    days_until_sunday = (6 - first_day.weekday()) % 7
    return first_day + timedelta(days=days_until_sunday + 7 * (n - 1))


def _tz_offset_str(naive_dt: datetime, tz_abbr: str | None) -> str | None:
    if not tz_abbr:
        return None
    abbr = tz_abbr.upper()
    if abbr == "EST":
        return "-05:00"
    if abbr == "EDT":
        return "-04:00"
    if abbr == "ET":
        dst_start = datetime.combine(_nth_sunday(naive_dt.year, 3, 2), datetime.min.time()).replace(hour=2)
        dst_end = datetime.combine(_nth_sunday(naive_dt.year, 11, 1), datetime.min.time()).replace(hour=2)
        return "-04:00" if dst_start <= naive_dt < dst_end else "-05:00"
    if abbr == "UTC":
        return "+00:00"
    return None


def _parse_date_token(date_part: str) -> date | None:
    tokens = date_part.split()
    if len(tokens) != 3:
        return None
    month_token = tokens[0]
    if month_token.lower() == "sept":
        month_token = "Sep"
        date_part = " ".join([month_token, tokens[1], tokens[2]])
    fmt = "%b %d, %Y" if len(month_token) == 3 else "%B %d, %Y"
    try:
        return datetime.strptime(date_part, fmt).date()
    except ValueError:
        return None


def parse_made_on(raw: str) -> tuple[str | None, str | None, str | None]:
    """Return (iso_date, iso_timestamp_or_None, normalized_raw)."""
    cleaned = re.sub(r"\s+", " ", raw).strip()
    m = MADE_ON_RE.match(cleaned)
    if not m:
        return None, None, None
    parsed_date = _parse_date_token(m.group(1))
    if parsed_date is None:
        return None, None, None

    iso_date = parsed_date.isoformat()
    time_part = m.group(2)
    tz_part = m.group(3)
    if not time_part:
        return iso_date, None, cleaned

    time_norm = re.sub(r"\s+", " ", time_part.strip().upper())
    try:
        parsed_time = datetime.strptime(time_norm, "%I:%M %p").time()
    except ValueError:
        return iso_date, None, cleaned

    naive_dt = datetime.combine(parsed_date, parsed_time)
    offset = _tz_offset_str(naive_dt, tz_part)
    iso_ts = f"{naive_dt.isoformat(timespec='seconds')}{offset}" if offset else naive_dt.isoformat(timespec="seconds")
    return iso_date, iso_ts, cleaned


def extract_account_last4(raw: str) -> str | None:
    if not raw:
        return None
    m = ACCOUNT_LAST4_RE.search(raw)
    if m:
        return m.group(1).upper()
    m2 = re.search(r"([A-Za-z0-9]{4})\s*$", raw.strip())
    return m2.group(1).upper() if m2 else None


def extract_summary_breakdowns(
    table_rows: list[tuple[str, str, str]],
) -> tuple[list[dict], list[dict]]:
    withdrawals: list[dict] = []
    deposits: list[dict] = []
    section: str | None = None

    for row_type, col1, col2 in table_rows:
        if row_type == "kv":
            key_low = col1.strip().lower()
            if key_low == "total withdrawals":
                section = "withdrawals"
            elif key_low == "total deposits":
                section = "deposits"
            else:
                section = None
        elif row_type == "bullet" and section is not None:
            amt_cents = signed_amount_str_to_cents(col2)
            if amt_cents is None:
                continue
            item = {"label": col1.strip(), "amount_cents": amt_cents}
            if section == "withdrawals":
                withdrawals.append(item)
            else:
                deposits.append(item)

    return withdrawals, deposits


def parse_chase_email(
    subject: str,
    html_body: str,
    plain_body: str,
    received_at: str,
    tag_rules: dict[str, dict] | None = None,
) -> tuple[str, dict | None, dict]:
    """Return (email_kind, payload_or_None, structural_summary)."""
    fields: dict[str, str] = {}
    lines: list[str] = []
    table_rows: list[tuple[str, str, str]] = []

    if html_body:
        parser = ChaseAlertHTMLParser()
        parser.feed(html_body)
        lines = parser.get_lines()
        table_rows = parser.table_rows
        for k, v in parser.kv_pairs:
            fields.setdefault(k.strip().lower(), v.strip())
    elif plain_body:
        lines = [
            re.sub(r"\s+", " ", ln).strip()
            for ln in plain_body.splitlines()
            if ln.strip()
        ]

    full_text = "\n".join(lines)
    subj_low = subject.strip().lower()
    summary = {
        "field_keys": sorted(fields.keys()),
        "headline_preview": lines[0][:80] if lines else "",
        "second_line_preview": lines[1][:80] if len(lines) > 1 else "",
    }

    # 1. Informational 30-day data-sharing reminder
    if (
        REMINDER_30DAY_BADGE_RE.search(full_text) and REMINDER_30DAY_BODY_RE.search(full_text)
    ) or subj_low.startswith("reminder: your data is being shared with"):
        return "ignored", {"reason": "30-day data-sharing reminder"}, summary

    # 1b. Informational overdraft or declined transaction notice
    if OVERDRAFT_NOTICE_RE.search(full_text) or subj_low.startswith(
        "you have a new notice on an overdraft or a declined transaction"
    ):
        return "ignored", {"reason": "overdraft/declined notice"}, summary

    # 1c. Informational credit-report past-due balance alert
    if subj_low == "you have a past-due balance" and (
        PAST_DUE_BODY_RE.search(full_text) or "credit report" in full_text.lower()
    ):
        return "ignored", {"reason": "credit-report past-due alert"}, summary

    # 1d. Informational statement-ready notice
    if (
        STATEMENT_READY_RE.search(full_text)
        or subj_low == "your latest statement is now available"
    ):
        return "ignored", {"reason": "statement ready notice"}, summary

    # 1e. Informational credit summary / credit score update
    if CREDIT_SUMMARY_RE.search(full_text) or CREDIT_SUMMARY_SUBJ_RE.search(
        subject.strip()
    ):
        return "ignored", {"reason": "credit summary notice"}, summary

    # 1f. Informational new-device sign-in alert (keep tighter than all security alerts)
    if (
        subj_low == "chase security alert: you signed in with a new device"
        or NEW_DEVICE_ALERT_RE.search(full_text)
    ):
        return "ignored", {"reason": "new device sign-in alert"}, summary

    # 2. Instant debit card transaction alert
    headline_match = DEBIT_HEADLINE_RE.search(full_text)
    if headline_match:
        headline_amount_cents = signed_amount_str_to_cents(headline_match.group(1))
        headline_merchant = re.sub(r"\s+", " ", headline_match.group(2)).strip()

        table_amount_raw = fields.get("amount")
        table_amount_cents = (
            signed_amount_str_to_cents(table_amount_raw) if table_amount_raw else None
        )

        if headline_amount_cents is None and table_amount_cents is None:
            return "unparsed", None, summary
        if (
            headline_amount_cents is not None
            and table_amount_cents is not None
            and abs(headline_amount_cents) != abs(table_amount_cents)
        ):
            summary["error"] = "headline and table amounts disagreed"
            return "unparsed", None, summary

        abs_amount_cents = (
            abs(table_amount_cents)
            if table_amount_cents is not None
            else abs(headline_amount_cents)
        )
        description = re.sub(
            r"\s+", " ", fields.get("description") or headline_merchant
        ).strip()

        made_on_raw = fields.get("made on", "")
        alert_date, _, made_on_norm = (
            parse_made_on(made_on_raw) if made_on_raw else (None, None, None)
        )
        if not alert_date:
            alert_date = received_at[:10]

        account_last4 = extract_account_last4(fields.get("account ending in", ""))
        return (
            "transaction_alert",
            {
                "tx_kind": "debit_card",
                "account_last4": account_last4,
                "alert_date": alert_date,
                "made_on_raw": made_on_norm or made_on_raw,
                "description": description,
                "amount_cents": -abs_amount_cents,
            },
            summary,
        )

    # 2b. Direct deposit posted alert (no description/payer field in email)
    deposit_match = DIRECT_DEPOSIT_HEADLINE_RE.search(full_text)
    if deposit_match:
        headline_amount_cents = signed_amount_str_to_cents(deposit_match.group(1))
        table_amount_raw = fields.get("amount")
        table_amount_cents = (
            signed_amount_str_to_cents(table_amount_raw) if table_amount_raw else None
        )

        if headline_amount_cents is None and table_amount_cents is None:
            return "unparsed", None, summary
        if (
            headline_amount_cents is not None
            and table_amount_cents is not None
            and abs(headline_amount_cents) != abs(table_amount_cents)
        ):
            summary["error"] = "headline and table amounts disagreed"
            return "unparsed", None, summary

        abs_amount_cents = (
            abs(table_amount_cents)
            if table_amount_cents is not None
            else abs(headline_amount_cents)
        )

        posted_raw = fields.get("posted", "")
        alert_date, posted_ts, posted_norm = (
            parse_made_on(posted_raw) if posted_raw else (None, None, None)
        )
        if not alert_date:
            alert_date = received_at[:10]

        account_last4 = extract_account_last4(fields.get("account ending in", ""))
        return (
            "transaction_alert",
            {
                "tx_kind": "direct_deposit",
                "account_last4": account_last4,
                "alert_date": alert_date,
                "posted_at": posted_ts,
                "posted_raw": posted_norm or posted_raw,
                "description": "Direct deposit",
                "amount_cents": abs_amount_cents,
            },
            summary,
        )

    # 2c. Transfer alert (outflow; external ACH/service or internal transfer)
    transfer_match = TRANSFER_HEADLINE_RE.search(full_text)
    if transfer_match and (
        "recipient" in fields or "sent on" in fields or "amount" in fields
    ):
        headline_amount_cents = signed_amount_str_to_cents(transfer_match.group(1))
        headline_recipient = re.sub(r"\s+", " ", transfer_match.group(2)).strip()

        table_amount_raw = fields.get("amount")
        table_amount_cents = (
            signed_amount_str_to_cents(table_amount_raw) if table_amount_raw else None
        )

        if headline_amount_cents is None and table_amount_cents is None:
            return "unparsed", None, summary
        if (
            headline_amount_cents is not None
            and table_amount_cents is not None
            and abs(headline_amount_cents) != abs(table_amount_cents)
        ):
            summary["error"] = "headline and table amounts disagreed"
            return "unparsed", None, summary

        abs_amount_cents = (
            abs(table_amount_cents)
            if table_amount_cents is not None
            else abs(headline_amount_cents)
        )
        recipient = re.sub(
            r"\s+", " ", fields.get("recipient") or headline_recipient
        ).strip()

        sent_on_raw = fields.get("sent on", "")
        alert_date, sent_ts, sent_on_norm = (
            parse_made_on(sent_on_raw) if sent_on_raw else (None, None, None)
        )
        if not alert_date:
            alert_date = received_at[:10]

        account_last4 = extract_account_last4(fields.get("account ending in", ""))
        suggested_category, tags = match_tag_rules(recipient, tag_rules or {})
        transfer_payload = {
            "tx_kind": "transfer_out",
            "account_last4": account_last4,
            "alert_date": alert_date,
            "sent_at": sent_ts,
            "sent_on_raw": sent_on_norm or sent_on_raw,
            "description": recipient,
            "amount_cents": -abs_amount_cents,
        }
        if suggested_category:
            transfer_payload["suggested_category"] = suggested_category
        if tags:
            transfer_payload["tags"] = tags
        return "transaction_alert", transfer_payload, summary

    # 3. Daily summary (EOD balance + withdrawals/deposits breakdowns)
    daily_match = DAILY_SUMMARY_RE.search(full_text)
    if daily_match and "end of day balance" in fields:
        as_of_date = _parse_date_token(daily_match.group(1))
        eod_cents = signed_amount_str_to_cents(fields["end of day balance"])
        if as_of_date is None or eod_cents is None:
            return "unparsed", None, summary

        withdrawals_cents = signed_amount_str_to_cents(fields.get("total withdrawals", ""))
        deposits_cents = signed_amount_str_to_cents(fields.get("total deposits", ""))
        withdrawals_breakdown, deposits_breakdown = extract_summary_breakdowns(table_rows)

        return (
            "eod_balance",
            {
                "alert_kind": "eod_balance",
                "account_last4": extract_account_last4(fields.get("account ending in", "")),
                "as_of": as_of_date.isoformat(),
                "end_of_day_balance_cents": eod_cents,
                "total_withdrawals_cents": withdrawals_cents,
                "total_deposits_cents": deposits_cents,
                "withdrawals_breakdown": withdrawals_breakdown,
                "deposits_breakdown": deposits_breakdown,
            },
            summary,
        )

    # 4. Low available balance alert
    below_match = BELOW_LIMIT_RE.search(full_text)
    if below_match and "available balance" in fields:
        avail_cents = signed_amount_str_to_cents(fields["available balance"])
        threshold_cents = signed_amount_str_to_cents(below_match.group(1))
        if avail_cents is None:
            return "unparsed", None, summary

        date_raw = fields.get("date", "")
        _, iso_ts, date_norm = parse_made_on(date_raw) if date_raw else (None, None, None)
        as_of = iso_ts or received_at
        return (
            "available_balance",
            {
                "alert_kind": "available_balance",
                "alert_subtype": "below_threshold",
                "account_last4": extract_account_last4(fields.get("account ending in", "")),
                "as_of": as_of,
                "as_of_raw": date_norm or date_raw,
                "available_balance_cents": avail_cents,
                "threshold_cents": threshold_cents,
                "is_overdrawn": avail_cents < 0,
            },
            summary,
        )

    # 5. Overdrawn alert
    if OVERDRAWN_RE.search(full_text) and "available balance" in fields:
        avail_cents = signed_amount_str_to_cents(fields["available balance"])
        if avail_cents is None:
            return "unparsed", None, summary

        as_of_raw = fields.get("as of", "")
        _, iso_ts, as_of_norm = (
            parse_made_on(as_of_raw) if as_of_raw else (None, None, None)
        )
        as_of = iso_ts or received_at
        return (
            "available_balance",
            {
                "alert_kind": "available_balance",
                "alert_subtype": "overdrawn",
                "account_last4": extract_account_last4(fields.get("account ending in", "")),
                "as_of": as_of,
                "as_of_raw": as_of_norm or as_of_raw,
                "available_balance_cents": avail_cents,
                "is_overdrawn": avail_cents < 0,
            },
            summary,
        )

    # 5b. Avoid overdraft fees update (Chase Overdraft Assist)
    if AVOID_OVERDRAFT_RE.search(full_text) and "available balance" in fields:
        avail_cents = signed_amount_str_to_cents(fields["available balance"])
        if avail_cents is None:
            return "unparsed", None, summary

        as_of_raw = fields.get("as of", "")
        _, iso_ts, as_of_norm = (
            parse_made_on(as_of_raw) if as_of_raw else (None, None, None)
        )
        as_of = iso_ts or received_at

        buffer_cents = None
        buf_match = OVERDRAFT_BUFFER_RE.search(full_text)
        if buf_match:
            try:
                dec = Decimal(buf_match.group(1).replace(",", ""))
                buffer_cents = int((dec * 100).to_integral_value(rounding=ROUND_HALF_UP))
            except InvalidOperation:
                buffer_cents = None

        cutoff_match = OVERDRAFT_CUTOFF_RE.search(full_text)
        deposit_cutoff = (
            re.sub(r"\s+", " ", cutoff_match.group(1)).strip()
            if cutoff_match
            else None
        )

        avail_payload = {
            "alert_kind": "available_balance",
            "alert_subtype": "avoid_overdraft_fee",
            "account_last4": extract_account_last4(fields.get("account ending in", "")),
            "as_of": as_of,
            "as_of_raw": as_of_norm or as_of_raw,
            "available_balance_cents": avail_cents,
            "is_overdrawn": avail_cents < 0,
        }
        if buffer_cents is not None:
            avail_payload["overdraft_assist_buffer_cents"] = buffer_cents
        if deposit_cutoff:
            avail_payload["deposit_cutoff"] = deposit_cutoff
        return "available_balance", avail_payload, summary

    return "unparsed", None, summary


def resolve_account_id(
    conn,
    account_last4: str | None,
    last4_map: dict[str, str],
    allow_checking_fallback: bool = False,
) -> tuple[int | None, str]:
    if account_last4:
        mapped_name = last4_map.get(account_last4.upper())
        if mapped_name:
            row = conn.execute(
                "SELECT id FROM accounts WHERE name = ?",
                (mapped_name,),
            ).fetchone()
            if row:
                return row["id"], mapped_name
            return None, f"account map points '{account_last4}' to missing account '{mapped_name}'"

    if allow_checking_fallback:
        rows = conn.execute(
            "SELECT id, name FROM accounts WHERE account_type = 'checking' ORDER BY id"
        ).fetchall()
        if len(rows) == 1:
            return rows[0]["id"], rows[0]["name"]

    hint = (
        f"add '{account_last4}' to secrets/accounts.json"
        if account_last4
        else "missing account last-4 digits"
    )
    return None, f"unmapped account ({hint})"


def clean_merchant_tokens(text: str) -> tuple[set[str], str]:
    upper = re.sub(r"[^A-Z0-9]+", " ", text.upper())
    tokens = [t for t in upper.split() if len(t) >= 2 and t not in MERCHANT_NOISE_WORDS]
    return set(tokens), " ".join(tokens)


def merchant_match_score(alert_desc: str, csv_desc: str) -> float:
    a_tokens, a_clean = clean_merchant_tokens(alert_desc)
    c_tokens, c_clean = clean_merchant_tokens(csv_desc)

    if a_tokens and c_tokens:
        overlap = len(a_tokens & c_tokens) / min(len(a_tokens), len(c_tokens))
        seq = SequenceMatcher(None, a_clean, c_clean).ratio()
        return max(overlap, seq)

    a_raw = re.sub(r"[^A-Z0-9]+", " ", alert_desc.upper()).strip()
    c_raw = re.sub(r"[^A-Z0-9]+", " ", csv_desc.upper()).strip()
    return SequenceMatcher(None, a_raw, c_raw).ratio()


def deposit_candidate_priority(row) -> int:
    tx_type = (row["tx_type"] or "").upper()
    details = (row["details"] or "").upper()
    desc = row["description"] or ""
    if "ACH_CREDIT" in tx_type or DIRECT_DEPOSIT_HINT_RE.search(desc):
        return 2
    if details in {"CREDIT", "DSLIP"} or "CREDIT" in tx_type or "DEPOSIT" in tx_type:
        return 1
    return 0


def find_best_csv_candidate(
    conn,
    account_id: int,
    alert_date_str: str,
    amount_cents: int,
    description: str,
    status: str,
    claimed_pending_ids: set[int],
    tx_kind: str = "debit_card",
    internal_only: bool = False,
):
    alert_dt = date.fromisoformat(alert_date_str)
    if tx_kind == "direct_deposit":
        start_date = (alert_dt - timedelta(days=DEPOSIT_MATCH_DAYS_BEFORE)).isoformat()
        end_date = (alert_dt + timedelta(days=DEPOSIT_MATCH_DAYS_AFTER)).isoformat()
    elif tx_kind == "transfer_out":
        start_date = (alert_dt - timedelta(days=TRANSFER_MATCH_DAYS_BEFORE)).isoformat()
        end_date = (alert_dt + timedelta(days=TRANSFER_MATCH_DAYS_AFTER)).isoformat()
    else:
        start_date = (alert_dt - timedelta(days=ALERT_MATCH_DAYS_BEFORE)).isoformat()
        end_date = (alert_dt + timedelta(days=ALERT_MATCH_DAYS_AFTER)).isoformat()

    internal_flag = 1 if internal_only else 0
    if status == "posted":
        rows = conn.execute(
            """
            SELECT id, posting_date, details, description, amount_cents, tx_type,
                   is_internal_transfer, category, notes
            FROM transactions
            WHERE account_id = ?
              AND source = 'csv_import'
              AND status = 'posted'
              AND amount_cents = ?
              AND is_internal_transfer = ?
              AND matched_email_id IS NULL
              AND posting_date BETWEEN ? AND ?
            """,
            (account_id, amount_cents, internal_flag, start_date, end_date),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, posting_date, details, description, amount_cents, tx_type,
                   is_internal_transfer, category, notes
            FROM transactions
            WHERE account_id = ?
              AND source = 'csv_import'
              AND status = 'pending'
              AND amount_cents = ?
              AND is_internal_transfer = ?
              AND posting_date BETWEEN ? AND ?
            """,
            (account_id, amount_cents, internal_flag, start_date, end_date),
        ).fetchall()

    best = None
    best_rank = None
    for row in rows:
        if status == "pending" and row["id"] in claimed_pending_ids:
            continue
        date_diff = abs((date.fromisoformat(row["posting_date"]) - alert_dt).days)
        if tx_kind == "direct_deposit":
            priority = deposit_candidate_priority(row)
            rank = (priority, -date_diff)
            score = 1.0 if priority == 2 else (0.75 if priority == 1 else 0.5)
        else:
            score = merchant_match_score(description, row["description"])
            if score < MIN_MERCHANT_SCORE:
                continue
            rank = (score, -date_diff)

        if best_rank is None or rank > best_rank:
            best_rank = rank
            best = (row, score)

    return best


def compute_alert_hash(message_id: str) -> str:
    return hashlib.sha256(f"gmail_alert:{message_id}".encode("utf-8")).hexdigest()


def reconcile_single_alert(
    conn,
    message_id: str,
    alert: dict,
    current_linked_tx_id: int | None,
    claimed_pending_ids: set[int],
    last4_map: dict[str, str],
    dry_run: bool,
    tag_rules: dict[str, dict] | None = None,
) -> str:
    tx_kind = alert.get("tx_kind", "debit_card")
    account_id, account_label = resolve_account_id(
        conn,
        alert.get("account_last4"),
        last4_map,
        allow_checking_fallback=(tx_kind == "debit_card"),
    )
    if account_id is None:
        return f"account unresolved ({account_label})"

    suggested_category, matched_tags = match_tag_rules(
        alert.get("description", ""), tag_rules or {}
    )
    if not matched_tags and alert.get("tags"):
        matched_tags = list(alert["tags"])
    if suggested_category is None and alert.get("suggested_category"):
        suggested_category = alert["suggested_category"]

    tag_suffix = ""
    if suggested_category or matched_tags:
        parts = []
        if suggested_category:
            parts.append(f"cat={suggested_category}")
        if matched_tags:
            parts.append(f"tags={','.join(matched_tags)}")
        tag_suffix = f" [{' '.join(parts)}]"

    current_tx = None
    if current_linked_tx_id is not None:
        current_tx = conn.execute(
            "SELECT id, source, status, category, notes FROM transactions WHERE id = ?",
            (current_linked_tx_id,),
        ).fetchone()
        if current_tx and current_tx["source"] == "csv_import" and current_tx["status"] == "posted":
            return f"already linked to posted CSV tx #{current_tx['id']}"

    posted_match = find_best_csv_candidate(
        conn,
        account_id,
        alert["alert_date"],
        alert["amount_cents"],
        alert["description"],
        "posted",
        claimed_pending_ids,
        tx_kind=tx_kind,
    )
    if posted_match is None and tx_kind == "transfer_out":
        # Fallback for Chase-to-Chase moves if Chase ever sends a Transfer alert for them
        posted_match = find_best_csv_candidate(
            conn,
            account_id,
            alert["alert_date"],
            alert["amount_cents"],
            alert["description"],
            "posted",
            claimed_pending_ids,
            tx_kind=tx_kind,
            internal_only=True,
        )

    if posted_match:
        row, score = posted_match
        is_internal = bool(row["is_internal_transfer"])
        apply_category = None if is_internal else suggested_category
        if not dry_run:
            if current_tx and current_tx["source"] == "gmail_alert":
                new_cat = (
                    row["category"]
                    if row["category"] is not None
                    else (current_tx["category"] if current_tx["category"] is not None else apply_category)
                )
                new_notes = row["notes"] if row["notes"] is not None else current_tx["notes"]
                conn.execute(
                    """
                    UPDATE transactions
                    SET matched_email_id = ?, category = ?, notes = ?
                    WHERE id = ?
                    """,
                    (message_id, new_cat, new_notes, row["id"]),
                )
                conn.execute(
                    "UPDATE processed_emails SET linked_transaction_id = ? WHERE message_id = ?",
                    (row["id"], message_id),
                )
                conn.execute("DELETE FROM transactions WHERE id = ?", (current_tx["id"],))
            else:
                new_cat = row["category"] if row["category"] is not None else apply_category
                conn.execute(
                    "UPDATE transactions SET matched_email_id = ?, category = ? WHERE id = ?",
                    (message_id, new_cat, row["id"]),
                )
                conn.execute(
                    "UPDATE processed_emails SET linked_transaction_id = ? WHERE message_id = ?",
                    (row["id"], message_id),
                )
        extra = " | internal transfer" if is_internal else tag_suffix
        return (
            f"matched posted CSV tx #{row['id']} "
            f"({row['posting_date']} | {row['description']} | score={score:.2f}){extra}"
        )

    pending_match = find_best_csv_candidate(
        conn,
        account_id,
        alert["alert_date"],
        alert["amount_cents"],
        alert["description"],
        "pending",
        claimed_pending_ids,
        tx_kind=tx_kind,
    )
    if pending_match is None and tx_kind == "transfer_out":
        pending_match = find_best_csv_candidate(
            conn,
            account_id,
            alert["alert_date"],
            alert["amount_cents"],
            alert["description"],
            "pending",
            claimed_pending_ids,
            tx_kind=tx_kind,
            internal_only=True,
        )

    if pending_match:
        row, score = pending_match
        claimed_pending_ids.add(row["id"])
        if current_tx and current_tx["source"] == "gmail_alert":
            if current_tx["category"] is None and current_tx["notes"] is None:
                if not dry_run:
                    conn.execute(
                        "UPDATE processed_emails SET linked_transaction_id = NULL WHERE message_id = ?",
                        (message_id,),
                    )
                    conn.execute("DELETE FROM transactions WHERE id = ?", (current_tx["id"],))
                return (
                    f"cleared gmail_alert placeholder; pending CSV tx #{row['id']} "
                    f"present ({row['posting_date']} | score={score:.2f})"
                )
            return f"kept annotated gmail_alert tx #{current_tx['id']} alongside pending CSV tx #{row['id']}"
        extra = " | internal transfer" if row["is_internal_transfer"] else tag_suffix
        return (
            f"matched pending CSV tx #{row['id']} "
            f"({row['posting_date']} | {row['description']} | score={score:.2f}; "
            f"link deferred until posted){extra}"
        )

    if current_tx and current_tx["source"] == "gmail_alert":
        return f"still awaiting CSV for gmail_alert tx #{current_tx['id']}"

    tx_details = "CREDIT" if alert["amount_cents"] > 0 else "DEBIT"
    tx_status = "posted" if tx_kind == "direct_deposit" else "pending"

    if not dry_run:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO transactions (
                account_id, posting_date, details, description,
                amount_cents, tx_type, balance_cents, check_or_slip,
                category, is_internal_transfer, source, status, import_hash, matched_email_id
            ) VALUES (?, ?, ?, ?, ?, 'GMAIL_ALERT', NULL, NULL, ?, 0, 'gmail_alert', ?, ?, ?)
            """,
            (
                account_id,
                alert["alert_date"],
                tx_details,
                alert["description"],
                alert["amount_cents"],
                suggested_category,
                tx_status,
                compute_alert_hash(message_id),
                message_id,
            ),
        )
        tx_id = cur.lastrowid
        if cur.rowcount == 0:
            existing = conn.execute(
                "SELECT id FROM transactions WHERE import_hash = ?",
                (compute_alert_hash(message_id),),
            ).fetchone()
            tx_id = existing["id"] if existing else None
        conn.execute(
            "UPDATE processed_emails SET linked_transaction_id = ? WHERE message_id = ?",
            (tx_id, message_id),
        )
        return f"inserted {tx_status} gmail_alert tx #{tx_id} ({account_label}){tag_suffix}"

    return (
        f"would insert {tx_status} gmail_alert tx "
        f"({account_label} | {alert['alert_date']} | {format_cents(alert['amount_cents'])}){tag_suffix}"
    )


def record_balance_snapshot(
    conn,
    message_id: str,
    email_kind: str,
    payload: dict,
    last4_map: dict[str, str],
    dry_run: bool,
) -> tuple[str, str]:
    """Return (status, detail_message)."""
    account_id, account_label = resolve_account_id(
        conn,
        payload.get("account_last4"),
        last4_map,
        allow_checking_fallback=False,
    )
    if account_id is None:
        return "unresolved", account_label

    if email_kind == "eod_balance":
        source = "email_eod"
        balance_cents = payload["end_of_day_balance_cents"]
    else:
        source = "email_available"
        balance_cents = payload["available_balance_cents"]
    as_of = payload["as_of"]

    existing = conn.execute(
        """
        SELECT id, balance_cents
        FROM balance_snapshots
        WHERE account_id = ? AND as_of = ? AND source = ?
        """,
        (account_id, as_of, source),
    ).fetchone()

    if existing is None:
        if not dry_run:
            conn.execute(
                """
                INSERT INTO balance_snapshots (account_id, as_of, balance_cents, source, source_ref)
                VALUES (?, ?, ?, ?, ?)
                """,
                (account_id, as_of, balance_cents, source, message_id),
            )
        verb = "would insert" if dry_run else "inserted"
        return "inserted", f"{verb} {source} snapshot for {account_label} ({as_of}: {format_cents(balance_cents)})"

    if existing["balance_cents"] == balance_cents:
        return "unchanged", f"already recorded ({source}, {account_label}, {as_of})"

    prev_cents = existing["balance_cents"]
    if not dry_run:
        conn.execute(
            """
            UPDATE balance_snapshots
            SET balance_cents = ?, source_ref = ?
            WHERE id = ?
            """,
            (balance_cents, message_id, existing["id"]),
        )
    verb = "would update" if dry_run else "updated"
    return (
        "updated",
        f"{verb} {source} snapshot for {account_label} ({as_of}: "
        f"{format_cents(prev_cents)} -> {format_cents(balance_cents)})",
    )


def _extract_error_reasons(err: HttpError) -> list[str]:
    if not err.content:
        return []
    raw_text = (
        err.content.decode("utf-8", errors="replace")
        if isinstance(err.content, bytes)
        else str(err.content)
    )
    try:
        data = json.loads(raw_text)
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    err_obj = data.get("error")
    if not isinstance(err_obj, dict):
        return []
    errors = err_obj.get("errors", [])
    if not isinstance(errors, list):
        return []
    return [str(item.get("reason", "")) for item in errors if isinstance(item, dict)]


def _parse_retry_after_seconds(resp) -> float | None:
    if not resp:
        return None
    raw = None
    for key, val in resp.items():
        if key.lower() == "retry-after":
            raw = str(val).strip()
            break
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        retry_dt = parsedate_to_datetime(raw)
        if retry_dt.tzinfo is None:
            retry_dt = retry_dt.replace(tzinfo=timezone.utc)
        return max(0.0, (retry_dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def _is_retryable_http_error(err: HttpError) -> tuple[bool, str]:
    status = int(getattr(err.resp, "status", 0) or 0)
    if status in RETRYABLE_HTTP_STATUSES:
        return True, f"HTTP {status}"
    if status == 403:
        reasons = _extract_error_reasons(err)
        matched = [r for r in reasons if r in RETRYABLE_403_REASONS]
        if matched:
            return True, f"HTTP 403 ({matched[0]})"
        reason_label = reasons[0] if reasons else "unknown"
        return False, f"HTTP 403 ({reason_label})"
    return False, f"HTTP {status}"


def execute_with_backoff(request, label: str = "Gmail API"):
    """Execute a googleapiclient request with jittered exponential backoff."""
    for attempt in range(MAX_API_RETRIES + 1):
        try:
            return request.execute()
        except HttpError as err:
            retryable, reason = _is_retryable_http_error(err)
            if not retryable:
                raise

            if attempt >= MAX_API_RETRIES:
                print(
                    f"[RATE-LIMIT] {label}: {reason}; "
                    f"max retries ({MAX_API_RETRIES}) reached."
                )
                raise

            retry_after = _parse_retry_after_seconds(err.resp)
            if retry_after is not None:
                if retry_after > MAX_RETRY_AFTER_SECONDS:
                    print(
                        f"[RATE-LIMIT] {label}: {reason}; server requested "
                        f"{retry_after:.0f}s wait (> {MAX_RETRY_AFTER_SECONDS:.0f}s cap). "
                        "Stopping cleanly so you can resume later."
                    )
                    raise
                sleep_seconds = retry_after + random.uniform(0.25, 1.0)
            else:
                exp_delay = min(
                    MAX_BACKOFF_SECONDS, BASE_BACKOFF_SECONDS * (2 ** attempt)
                )
                sleep_seconds = exp_delay + random.uniform(0.0, 1.0)

            print(
                f"[RATE-LIMIT] {label}: {reason} — retrying in {sleep_seconds:.1f}s "
                f"(attempt {attempt + 1}/{MAX_API_RETRIES})..."
            )
            time.sleep(sleep_seconds)


def list_matching_message_ids(service, query: str, max_results: int) -> list[str]:
    ids: list[str] = []
    page_token = None
    unlimited = max_results <= 0

    while True:
        batch_size = 100 if unlimited else min(100, max_results - len(ids))
        if batch_size <= 0:
            break
        request = (
            service.users()
            .messages()
            .list(userId="me", q=query, maxResults=batch_size, pageToken=page_token)
        )
        resp = execute_with_backoff(request, label="messages.list")
        for msg in resp.get("messages", []):
            ids.append(msg["id"])
        page_token = resp.get("nextPageToken")
        if not page_token or (not unlimited and len(ids) >= max_results):
            break

    return ids


def format_cents(cents: int | None) -> str:
    if cents is None:
        return "?"
    sign = "-" if cents < 0 else ""
    abs_c = abs(cents)
    return f"{sign}${abs_c // 100}.{abs_c % 100:02d}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch Chase alerts from Gmail and reconcile against SQLite."
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=50,
        help="Max Gmail messages to inspect (0 = all matching messages). Default: 50.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and preview matches without modifying the database.",
    )
    parser.add_argument(
        "--reprocess-unparsed",
        action="store_true",
        help="Re-fetch and re-parse messages currently marked email_kind='unparsed'.",
    )
    parser.add_argument(
        "--show-unparsed-summary",
        action="store_true",
        help="Print structural summary (field names & first lines) of unparsed messages.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_FETCH_DELAY_SECONDS,
        help=f"Seconds to pause between full email fetches (0 to disable). Default: {DEFAULT_FETCH_DELAY_SECONDS}.",
    )
    args = parser.parse_args()

    init_db()
    last4_map = load_account_last4_map()
    tag_rules = load_tag_rules()
    service = get_gmail_service()

    query = f"label:{GMAIL_LABEL} from:{CHASE_ALERT_SENDER}"
    message_ids = list_matching_message_ids(service, query, args.max_results)
    print(f"Found {len(message_ids)} message(s) matching: {query}")

    counts = {
        "skipped_seen": 0,
        "transaction_alert": 0,
        "eod_balance": 0,
        "available_balance": 0,
        "unparsed": 0,
        "ignored": 0,
    }
    snap_counts = {"inserted": 0, "updated": 0, "unchanged": 0, "unresolved": 0}
    claimed_pending_ids: set[int] = set()
    fetched_count = 0

    with get_connection() as conn:
        for msg_id in message_ids:
            existing = conn.execute(
                "SELECT email_kind FROM processed_emails WHERE message_id = ?",
                (msg_id,),
            ).fetchone()
            if existing:
                if not (args.reprocess_unparsed and existing["email_kind"] == "unparsed"):
                    counts["skipped_seen"] += 1
                    continue

            if fetched_count > 0 and args.delay > 0:
                time.sleep(args.delay)
            full_msg = execute_with_backoff(
                service.users()
                .messages()
                .get(userId="me", id=msg_id, format="full"),
                label=f"messages.get({msg_id[:8]})",
            )
            fetched_count += 1
            payload = full_msg.get("payload", {})
            headers = payload.get("headers", [])
            subject = (get_header_values(headers, "Subject") or [""])[0]
            date_header = (get_header_values(headers, "Date") or [""])[0]
            sender_raw = (get_header_values(headers, "From") or [""])[0]
            received_at = parse_received_at(date_header)

            auth_ok, auth_reason = verify_chase_auth(headers)
            if not auth_ok:
                counts["ignored"] += 1
                print(f"[IGNORED] {received_at} | {subject} — auth check failed: {auth_reason}")
                if not args.dry_run:
                    conn.execute(
                        """
                        INSERT INTO processed_emails (message_id, received_at, sender, subject, email_kind)
                        VALUES (?, ?, ?, ?, 'ignored')
                        ON CONFLICT(message_id) DO UPDATE SET
                            email_kind = 'ignored',
                            processed_at = datetime('now')
                        """,
                        (msg_id, received_at, sender_raw, subject),
                    )
                    conn.commit()
                continue

            html_body, plain_body = extract_body_parts(payload)
            email_kind, parsed_payload, summary = parse_chase_email(
                subject, html_body, plain_body, received_at, tag_rules=tag_rules
            )

            if email_kind == "ignored":
                counts["ignored"] += 1
                reason = parsed_payload["reason"] if parsed_payload else "ignored"
                reason_json = json.dumps(parsed_payload, separators=(",", ":")) if parsed_payload else None
                print(f"[IGNORED-INFO] {received_at} | {subject} ({reason})")
                if not args.dry_run:
                    conn.execute(
                        """
                        INSERT INTO processed_emails (
                            message_id, received_at, sender, subject, email_kind, alert_payload_json
                        ) VALUES (?, ?, ?, ?, 'ignored', ?)
                        ON CONFLICT(message_id) DO UPDATE SET
                            email_kind = 'ignored',
                            alert_payload_json = excluded.alert_payload_json,
                            processed_at = datetime('now')
                        """,
                        (msg_id, received_at, sender_raw, subject, reason_json),
                    )
                    conn.commit()
                continue

            if email_kind == "unparsed" or parsed_payload is None:
                counts["unparsed"] += 1
                print(f"[UNPARSED] {received_at} | {subject} ({auth_reason})")
                if args.show_unparsed_summary:
                    print(f"    summary: {summary}")
                if not args.dry_run:
                    conn.execute(
                        """
                        INSERT INTO processed_emails (message_id, received_at, sender, subject, email_kind)
                        VALUES (?, ?, ?, ?, 'unparsed')
                        ON CONFLICT(message_id) DO UPDATE SET
                            email_kind = 'unparsed',
                            processed_at = datetime('now')
                        """,
                        (msg_id, received_at, sender_raw, subject),
                    )
                    conn.commit()
                continue

            counts[email_kind] += 1
            payload_json = json.dumps(parsed_payload, separators=(",", ":"))
            if not args.dry_run:
                conn.execute(
                    """
                    INSERT INTO processed_emails (
                        message_id, received_at, sender, subject, email_kind, alert_payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(message_id) DO UPDATE SET
                        email_kind = excluded.email_kind,
                        alert_payload_json = excluded.alert_payload_json,
                        processed_at = datetime('now')
                    """,
                    (msg_id, received_at, sender_raw, subject, email_kind, payload_json),
                )
                conn.commit()
            elif email_kind == "transaction_alert":
                outcome = reconcile_single_alert(
                    conn,
                    msg_id,
                    parsed_payload,
                    None,
                    claimed_pending_ids,
                    last4_map,
                    dry_run=True,
                    tag_rules=tag_rules,
                )
                print(
                    f"[ALERT] {parsed_payload['alert_date']} | "
                    f"{format_cents(parsed_payload['amount_cents'])} | "
                    f"{parsed_payload['description']} ({auth_reason}) -> {outcome}"
                )
            elif email_kind == "eod_balance":
                status, detail = record_balance_snapshot(
                    conn, msg_id, email_kind, parsed_payload, last4_map, dry_run=True
                )
                snap_counts[status] += 1
                wd_n = len(parsed_payload["withdrawals_breakdown"])
                dep_n = len(parsed_payload["deposits_breakdown"])
                print(
                    f"[EOD] {parsed_payload['as_of']} | "
                    f"bal={format_cents(parsed_payload['end_of_day_balance_cents'])} | "
                    f"wd={format_cents(parsed_payload['total_withdrawals_cents'])} ({wd_n} item(s)) | "
                    f"dep={format_cents(parsed_payload['total_deposits_cents'])} ({dep_n} item(s)) -> {detail}"
                )
            elif email_kind == "available_balance":
                status, detail = record_balance_snapshot(
                    conn, msg_id, email_kind, parsed_payload, last4_map, dry_run=True
                )
                snap_counts[status] += 1
                extra_bits = []
                if parsed_payload.get("overdraft_assist_buffer_cents") is not None:
                    extra_bits.append(
                        f"buffer={format_cents(parsed_payload['overdraft_assist_buffer_cents'])}"
                    )
                if parsed_payload.get("deposit_cutoff"):
                    extra_bits.append(f"cutoff={parsed_payload['deposit_cutoff']}")
                extra_str = f" ({', '.join(extra_bits)})" if extra_bits else ""
                print(
                    f"[AVAIL:{parsed_payload['alert_subtype']}] {parsed_payload['as_of']} | "
                    f"{format_cents(parsed_payload['available_balance_cents'])}{extra_str} -> {detail}"
                )

        if not args.dry_run:
            stored_alerts = conn.execute(
                """
                SELECT pe.message_id, pe.alert_payload_json, pe.linked_transaction_id
                FROM processed_emails pe
                LEFT JOIN transactions t ON t.id = pe.linked_transaction_id
                WHERE pe.email_kind = 'transaction_alert'
                  AND pe.alert_payload_json IS NOT NULL
                  AND (
                      pe.linked_transaction_id IS NULL
                      OR t.source = 'gmail_alert'
                  )
                ORDER BY pe.received_at ASC
                """
            ).fetchall()

            for row in stored_alerts:
                alert = json.loads(row["alert_payload_json"])
                outcome = reconcile_single_alert(
                    conn,
                    row["message_id"],
                    alert,
                    row["linked_transaction_id"],
                    claimed_pending_ids,
                    last4_map,
                    dry_run=False,
                    tag_rules=tag_rules,
                )
                print(
                    f"[RECONCILE] {alert['alert_date']} | {format_cents(alert['amount_cents'])} | "
                    f"{alert['description']} -> {outcome}"
                )

            stored_balances = conn.execute(
                """
                SELECT message_id, email_kind, alert_payload_json
                FROM processed_emails
                WHERE email_kind IN ('eod_balance', 'available_balance')
                  AND alert_payload_json IS NOT NULL
                ORDER BY received_at ASC
                """
            ).fetchall()

            for row in stored_balances:
                b_payload = json.loads(row["alert_payload_json"])
                status, detail = record_balance_snapshot(
                    conn, row["message_id"], row["email_kind"], b_payload, last4_map, dry_run=False
                )
                snap_counts[status] += 1
                if status in {"inserted", "updated", "unresolved"}:
                    print(f"[SNAPSHOT] {detail}")

    mode = "DRY RUN" if args.dry_run else "LIVE"
    print(
        f"\nDone ({mode}): "
        f"{counts['transaction_alert']} tx alert(s), "
        f"{counts['eod_balance']} EOD summary(s), "
        f"{counts['available_balance']} available-balance alert(s), "
        f"{counts['unparsed']} unparsed, "
        f"{counts['ignored']} ignored, "
        f"{counts['skipped_seen']} already seen."
    )
    print(
        f"Balance snapshots: "
        f"{snap_counts['inserted']} inserted, "
        f"{snap_counts['updated']} updated, "
        f"{snap_counts['unchanged']} unchanged, "
        f"{snap_counts['unresolved']} unresolved."
    )


if __name__ == "__main__":
    main()
