"""Parses uploaded bank-statement CSVs into a normalized shape.

Bank export formats vary a lot: some use a single signed `amount` column,
others split `debit`/`credit`; some start with account-summary lines before
the real header, use `;` or tab delimiters, write `₹1,20,000.50 Dr` instead
of a signed number, or date rows as `01-Aug-26`. We recognize common header
spellings and propose a column mapping; if we can't confidently guess a
column, the caller surfaces it to the user to map by hand instead of
silently guessing wrong.
"""
import csv
import io
import re
import warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import pandas as pd

from app.core.validation import MAX_AMOUNT_MINOR, is_plausible_txn_date

REQUIRED_FIELDS = ["date", "description", "amount"]

# Alternative shape: separate debit/credit columns instead of one signed amount.
DEBIT_CREDIT_FIELDS = ["date", "description", "debit", "credit"]

HEADER_SYNONYMS: dict[str, list[str]] = {
    "date": [
        "date",
        "transaction date",
        "txn date",
        "value date",
        "posting date",
        "tran date",
        "trans date",
        "booking date",
        "transaction_date",
    ],
    "description": [
        "description",
        "narration",
        "particulars",
        "details",
        "memo",
        "transaction details",
        "transaction remarks",
        "remarks",
        "narrative",
        "transaction description",
        "payee",
        "merchant",
    ],
    "amount": ["amount", "amount (inr)", "amount(inr)", "transaction amount", "value", "amt"],
    "debit": [
        "debit",
        "withdrawal",
        "withdrawals",
        "withdrawal amt",
        "withdrawal amount",
        "debit amount",
        "paid out",
        "money out",
        "dr",
    ],
    "credit": [
        "credit",
        "deposit",
        "deposits",
        "deposit amt",
        "deposit amount",
        "credit amount",
        "paid in",
        "money in",
        "cr",
    ],
}

_ALL_SYNONYMS = {s for synonyms in HEADER_SYNONYMS.values() for s in synonyms}

# How many leading lines to scan for the real header (bank exports often
# start with account-holder / period / balance lines).
_HEADER_SCAN_LINES = 50

MAX_PREVIEW_ROWS = 20

_DESCRIPTION_MAX_LENGTH = 255


class CsvFormatError(ValueError):
    """The upload isn't a usable CSV. The message is written for the end user."""


@dataclass
class ColumnMapping:
    date: str | None = None
    description: str | None = None
    amount: str | None = None
    debit: str | None = None
    credit: str | None = None

    def is_complete(self) -> bool:
        has_signed_amount = bool(self.date and self.description and self.amount)
        has_debit_credit = bool(self.date and self.description and (self.debit or self.credit))
        return has_signed_amount or has_debit_credit


@dataclass
class ParsedPreview:
    columns: list[str]
    suggested_mapping: ColumnMapping
    sample_rows: list[dict] = field(default_factory=list)
    total_rows: int = 0
    header_row: int = 0  # 0-based index among non-blank rows where the header was found


# --- reading ----------------------------------------------------------------


def _guard_text_file(raw: bytes) -> None:
    head = raw[:8]
    if head.startswith(b"PK\x03\x04"):
        raise CsvFormatError("That looks like an Excel file (.xlsx). Save or export it as CSV and upload that.")
    if head.startswith(b"%PDF"):
        raise CsvFormatError("That looks like a PDF. Export your statement as CSV and upload that.")
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
        raise CsvFormatError("That looks like an image. Use 'Scan a screenshot' for images.")
    is_utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
    if not is_utf16 and b"\x00" in raw[:4096]:
        raise CsvFormatError("That file doesn't look like a CSV. Export your statement as CSV and upload that.")


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _norm_header(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower()).rstrip(".:")


def _sniff_delimiter(text: str) -> str:
    sample = text[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _detect_header_row(rows: list[list[str]]) -> int:
    best_index, best_score = 0, 0
    for index, cells in enumerate(rows[:_HEADER_SCAN_LINES]):
        score = sum(1 for cell in cells if _norm_header(cell) in _ALL_SYNONYMS)
        if score > best_score:
            best_index, best_score = index, score
    return best_index if best_score >= 2 else 0


def _unique_column_names(header: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    names: list[str] = []
    for position, cell in enumerate(header):
        name = cell.strip() or f"Column {position + 1}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        names.append(name if count == 0 else f"{name} ({count + 1})")
    return names


def read_csv_with_header(raw: bytes) -> tuple[pd.DataFrame, int]:
    """Returns (dataframe, header_row_index). Everything is read as strings;
    fully blank lines are dropped; the header is auto-located within the
    first lines so summary preambles don't break parsing."""
    if not raw or not raw.strip():
        raise CsvFormatError("That file is empty.")
    _guard_text_file(raw)

    text = _decode(raw)
    rows = list(csv.reader(io.StringIO(text), delimiter=_sniff_delimiter(text)))
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        raise CsvFormatError("That file is empty.")

    header_index = _detect_header_row(rows)
    columns = _unique_column_names(rows[header_index])
    width = len(columns)
    body = [(r + [""] * width)[:width] for r in rows[header_index + 1 :]]
    if not body:
        raise CsvFormatError("No transaction rows found below the header.")

    return pd.DataFrame(body, columns=columns, dtype=str), header_index


def read_csv_bytes(raw: bytes) -> pd.DataFrame:
    return read_csv_with_header(raw)[0]


def suggest_mapping(columns: list[str]) -> ColumnMapping:
    normalized = {c: _norm_header(c) for c in columns}
    mapping = ColumnMapping()

    for field_name, synonyms in HEADER_SYNONYMS.items():
        for original, lowered in normalized.items():
            if lowered in synonyms:
                setattr(mapping, field_name, original)
                break

    return mapping


def validate_mapping(columns: list[str], mapping: ColumnMapping) -> None:
    """Rejects a mapping that points at columns the file doesn't have —
    possible once the user can edit the mapping by hand."""
    for field_name in ("date", "description", "amount", "debit", "credit"):
        chosen = getattr(mapping, field_name)
        if chosen is not None and chosen not in columns:
            raise CsvFormatError(f"Column '{chosen}' isn't in this file.")
    if not mapping.is_complete():
        raise CsvFormatError("Pick a date column, a description column, and an amount (or debit/credit) column.")


def build_preview(raw: bytes) -> ParsedPreview:
    df, header_index = read_csv_with_header(raw)
    mapping = suggest_mapping(list(df.columns))
    sample = df.head(MAX_PREVIEW_ROWS).to_dict(orient="records")
    return ParsedPreview(
        columns=list(df.columns),
        suggested_mapping=mapping,
        sample_rows=sample,
        total_rows=len(df),
        header_row=header_index,
    )


# --- value parsing ----------------------------------------------------------

_CURRENCY_RE = re.compile(r"(?i)(?:rs\.?|inr|usd|eur|gbp|[₹$€£])")
_DECIMAL_COMMA_RE = re.compile(r",\d{1,2}(?:-|dr|cr)?$", re.IGNORECASE)
_AMOUNT_RE = re.compile(r"(?i)^([+-]?)(\d+(?:\.\d+)?|\.\d+)(-|dr|cr)?$")
_MAX_AMOUNT_DIGITS = 14


def parse_amount(value: object) -> int | None:
    """Parses a messy amount string into signed minor units, or None if it
    isn't a number. Handles currency symbols/codes, comma grouping (western
    or Indian), parentheses and trailing '-' as negative, and 'Dr'/'Cr'
    suffixes (Dr = debit = negative, Cr = credit = positive)."""
    text = str(value).strip()
    if not text:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    text = _CURRENCY_RE.sub("", text)
    for junk in ("\u00a0", " "):
        text = text.replace(junk, "")
    # Thousands groups (western 1,250 or Indian 12,34,567) always end in
    # exactly three digits, so a comma followed by one or two final digits can
    # only be a decimal comma (640,00 / 1.250,50). Reading that as a thousands
    # separator would turn Rs 640 into Rs 64,000.
    if _DECIMAL_COMMA_RE.search(text):
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")

    match = _AMOUNT_RE.match(text)
    if not match:
        return None
    sign, digits, suffix = match.groups()
    if len(digits) > _MAX_AMOUNT_DIGITS:
        return None

    if sign == "-" or suffix in ("-",) or (suffix and suffix.lower() == "dr"):
        negative = True
    if suffix and suffix.lower() == "cr":
        negative = False

    try:
        minor = int((Decimal(digits) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None
    return -minor if negative else minor


_DATE_FORMATS = (
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d/%b/%Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
)
_TRAILING_TIME_RE = re.compile(r"[\sT]+\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\s*(?:[AaPp][Mm])?(?:Z|[+-]\d{2}:?\d{2})?$")


def _plausible(candidate: date) -> bool:
    return is_plausible_txn_date(candidate)


def parse_date(value: object) -> date | None:
    """Parses the date formats Indian bank exports actually use. Day-first is
    tried before month-first, since an INR statement's `01/08/2026` is
    overwhelmingly 1 August. Dates outside the window manual entry allows (before
    1990, or more than a day ahead) are rejected rather than imported."""
    text = str(value).strip()
    if not text:
        return None

    candidates = [text]
    stripped = _TRAILING_TIME_RE.sub("", text).strip()
    if stripped and stripped != text:
        candidates.append(stripped)

    for candidate in candidates:
        for fmt in _DATE_FORMATS:
            try:
                parsed = datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
            return parsed if _plausible(parsed) else None

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        return parsed if _plausible(parsed) else None
    except ValueError:
        pass

    for dayfirst in (True, False):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # pandas warns when the guess contradicts dayfirst
            fallback = pd.to_datetime(stripped or text, dayfirst=dayfirst, errors="coerce")
        if not pd.isna(fallback):
            parsed = fallback.date()
            return parsed if _plausible(parsed) else None
    return None


# --- normalization ----------------------------------------------------------


@dataclass
class NormalizedRow:
    date: str  # ISO yyyy-mm-dd
    description: str
    amount_minor: int  # signed
    source_row_index: int  # position in the original CSV — lets a category
    # override picked in the preview (which only shows the first N rows)
    # survive rows being skipped as unparseable in between.


def normalize_rows(raw: bytes, mapping: ColumnMapping) -> tuple[list[NormalizedRow], int]:
    """Returns (rows, skipped_count) — skipped rows had an unparseable date,
    a blank description, or an unparseable or zero amount. Fully blank lines
    are dropped before this and never counted as skipped."""
    if not mapping.is_complete():
        raise ValueError("Column mapping is incomplete.")

    df = read_csv_bytes(raw)
    rows: list[NormalizedRow] = []
    skipped = 0

    for row_index, record in df.iterrows():
        parsed_date = parse_date(record[mapping.date])
        if parsed_date is None:
            skipped += 1
            continue  # unparseable row — skipped rather than guessed at

        description = str(record[mapping.description]).strip()[:_DESCRIPTION_MAX_LENGTH]
        if not description:
            skipped += 1
            continue

        if mapping.amount:
            amount_minor = parse_amount(record[mapping.amount])
            if amount_minor is None:
                skipped += 1
                continue
        else:
            debit_text = str(record.get(mapping.debit, "") or "").strip() if mapping.debit else ""
            credit_text = str(record.get(mapping.credit, "") or "").strip() if mapping.credit else ""
            debit = parse_amount(debit_text) if debit_text else 0
            credit = parse_amount(credit_text) if credit_text else 0
            if debit is None or credit is None:
                skipped += 1
                continue
            # Some exports write debits as negative numbers; the column
            # itself already says which direction it is, so use magnitude.
            amount_minor = abs(credit) - abs(debit)

        if amount_minor == 0 or abs(amount_minor) > MAX_AMOUNT_MINOR:
            skipped += 1  # zero is meaningless; above the cap won't fit the column
            continue

        rows.append(
            NormalizedRow(
                date=parsed_date.isoformat(),
                description=description,
                amount_minor=int(amount_minor),
                source_row_index=int(row_index),
            )
        )

    return rows, skipped
