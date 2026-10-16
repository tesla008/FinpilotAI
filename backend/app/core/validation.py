"""Single source of truth for validating the three things every transaction
write path (manual entry, CSV import, screenshot import) accepts from a user:
the amount, the description, and the date.

Money is handled with `Decimal` and integer minor units only — never float —
so `1,200.50`, `0.1 + 0.2`-style inputs and half-paise rounding can't drift.
"""
import math
import re
import threading
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

# transactions.amount_minor is a 32-bit INTEGER column (Postgres: max
# 2,147,483,647). Capping at Rs 2 crore keeps every legal value inside it, so a
# huge amount is a clean validation error instead of a database 500 in prod.
MAX_AMOUNT_MINOR = 2_000_000_000
MAX_DESCRIPTION_LENGTH = 255

EARLIEST_TXN_DATE = date(1990, 1, 1)
# A user west of the server's clock can legitimately be a calendar day ahead of
# UTC (e.g. 00:30 IST is still "yesterday" in UTC), so "today" gets a day of grace.
FUTURE_GRACE_DAYS = 1


class MoneyError(ValueError):
    """The amount isn't usable. The message is written for the end user."""


# --- amount -----------------------------------------------------------------

# Western (1,200,000) or Indian (12,00,000) thousands grouping, or none at all.
_GROUPED_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)"
_AMOUNT_TEXT_RE = re.compile(rf"^([+-]?)({_GROUPED_NUMBER})(?:\.(\d+))?$")
_CURRENCY_PREFIX_RE = re.compile(r"^(?:rs\.?|inr|usd|eur|gbp|[₹$€£])\s*", re.IGNORECASE)


def format_max_amount() -> str:
    return f"{MAX_AMOUNT_MINOR // 100:,}"


def parse_money_to_minor(value: object) -> int:
    """Parses a user-supplied amount (major units: rupees) into signed minor
    units (paise), exactly. Accepts ints, floats, Decimals and strings such as
    "1,200.50", "₹ 450" or "-75.5". Rejects empty, NaN/Infinity, exponents,
    more than 2 decimal places, zero, and anything above the maximum."""
    if isinstance(value, bool) or value is None:
        raise MoneyError("Enter an amount.")

    if isinstance(value, (int, Decimal)):
        decimal_value = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise MoneyError("Enter a valid amount.")
        decimal_value = Decimal(str(value))  # shortest repr, not the binary expansion
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise MoneyError("Enter an amount.")
        sign_prefix = ""
        if text[0] in "+-":
            sign_prefix, text = text[0], text[1:].lstrip()
        text = _CURRENCY_PREFIX_RE.sub("", text).replace(" ", "").replace(" ", "")
        match = _AMOUNT_TEXT_RE.match(sign_prefix + text)
        if not match:
            raise MoneyError("Enter a valid amount, like 1,200.50.")
        sign, whole, fraction = match.groups()
        if fraction is not None and len(fraction) > 2:
            raise MoneyError("An amount can have at most 2 decimal places.")
        try:
            decimal_value = Decimal(f"{sign}{whole.replace(',', '')}.{fraction or '0'}")
        except InvalidOperation as exc:
            raise MoneyError("Enter a valid amount, like 1,200.50.") from exc
    else:
        raise MoneyError("Enter a valid amount.")

    if not decimal_value.is_finite():
        raise MoneyError("Enter a valid amount.")
    scaled = decimal_value * 100
    if scaled != scaled.to_integral_value():
        raise MoneyError("An amount can have at most 2 decimal places.")

    minor = int(scaled)
    check_amount_minor(minor)
    return minor


def check_amount_minor(minor: int) -> int:
    """Validates an already-minor amount (the canonical stored form)."""
    if minor == 0:
        raise MoneyError("Amount can't be zero.")
    if abs(minor) > MAX_AMOUNT_MINOR:
        raise MoneyError(f"Amount can't be more than ₹{format_max_amount()}.")
    return minor


# --- description ------------------------------------------------------------

# Bidirectional-override characters let text visually masquerade as something
# else ("trojan source" spoofing); they have no place in a merchant name.
_BIDI_CONTROLS = {*map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A))}


def clean_description(text: str) -> str:
    """Normalises free text for storage: Unicode NFC, control characters
    removed (tab/newline/CR become spaces), whitespace runs collapsed, trimmed.
    Emoji and non-Latin scripts are preserved. Raises ValueError if nothing is
    left, the text is too long, or it isn't valid Unicode."""
    try:
        text.encode("utf-8")  # lone surrogates can't be stored
    except UnicodeEncodeError as exc:
        raise ValueError("Description contains invalid characters.") from exc

    text = unicodedata.normalize("NFC", text)
    kept: list[str] = []
    for ch in text:
        if ch in "\t\n\r  ":
            kept.append(" ")
        elif ch in _BIDI_CONTROLS or unicodedata.category(ch) == "Cc":
            continue  # includes NUL, which Postgres refuses outright
        else:
            kept.append(ch)
    cleaned = re.sub(r"\s+", " ", "".join(kept)).strip()

    if not cleaned:
        raise ValueError("Enter a description.")
    if len(cleaned) > MAX_DESCRIPTION_LENGTH:
        raise ValueError(f"Description can be at most {MAX_DESCRIPTION_LENGTH} characters.")
    return cleaned


# --- date -------------------------------------------------------------------


def latest_allowed_txn_date(today: date | None = None) -> date:
    base = today or datetime.now(timezone.utc).date()
    return base + timedelta(days=FUTURE_GRACE_DAYS)


def is_plausible_txn_date(candidate: date) -> bool:
    return EARLIEST_TXN_DATE <= candidate <= latest_allowed_txn_date()


def check_txn_date(candidate: date) -> date:
    if candidate > latest_allowed_txn_date():
        raise ValueError("Date can't be in the future.")
    if candidate < EARLIEST_TXN_DATE:
        raise ValueError(f"Date can't be before {EARLIEST_TXN_DATE.year}.")
    return candidate


# --- per-user write serialisation -------------------------------------------

_WRITE_LOCKS = [threading.Lock() for _ in range(64)]


def user_write_lock(user_id: str) -> threading.Lock:
    """Serialises the check-then-insert in a user's transaction writes so two
    simultaneous identical requests can't both pass the duplicate check. This
    is in-process only: it covers concurrent requests to one server process,
    not several worker processes."""
    return _WRITE_LOCKS[hash(user_id) % len(_WRITE_LOCKS)]
