"""Phase 2: hardened CSV parsing, flagged (not dropped) duplicates, the shared
bulk-save step, and multi-transaction screenshot extraction."""
import io
import uuid
from datetime import date

import pytest
from PIL import Image

from app.ai.extraction import ExtractionFailedError, extract_transactions
from app.ai.vision_schema import ExtractionBatch
from app.ingestion import staging
from app.ingestion.csv_parser import (
    ColumnMapping,
    CsvFormatError,
    build_preview,
    normalize_rows,
    parse_amount,
    parse_date,
    validate_mapping,
)
from app.ingestion.dedup import flag_duplicates
from app.ingestion.service import build_review_rows, insert_reviewed_rows
from app.llm.base import LLMUnavailableError
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.transaction import BulkRow


def _user_id() -> str:
    # Tests share one on-disk DB, so every test that writes gets its own user.
    return str(uuid.uuid4())


# --- amount parsing ---


@pytest.mark.parametrize(
    "text, expected",
    [
        ("250", 25000),
        ("-250.50", -25050),
        ("+1,200.00", 120000),
        ("₹1,20,000.50", 12000050),
        ("Rs. 450", 45000),
        ("INR 1,000", 100000),
        ("$12.34", 1234),
        ("(500.00)", -50000),
        ("500.00-", -50000),
        ("1,200.00 Dr", -120000),
        ("1,200.00 CR", 120000),
        ("-₹1,200", -120000),
        ("0.005", 1),  # half-up on the paise
        ("640,00", 64000),  # decimal comma (European export) - NOT 64,000
        ("-640,00", -64000),
        ("1.250,50", 125050),
        ("0,5", 50),
        ("1,250", 125000),  # three digits after the comma = thousands, not a decimal
        ("12,34,567", 123456700),  # Indian grouping
        ("640,00 Dr", -64000),
    ],
)
def test_parse_amount_handles_real_world_formats(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "abc", "12.3.4", "1e5", "N/A"])
def test_parse_amount_rejects_non_numbers(text):
    assert parse_amount(text) is None


# --- date parsing ---


@pytest.mark.parametrize(
    "text, expected",
    [
        ("01/08/2026", date(2026, 8, 1)),  # day-first for INR statements
        ("01-08-2026", date(2026, 8, 1)),
        ("2026-08-01", date(2026, 8, 1)),
        ("01 Aug 2026", date(2026, 8, 1)),
        ("01-Aug-26", date(2026, 8, 1)),
        ("Aug 1, 2026", date(2026, 8, 1)),
        ("01/08/26", date(2026, 8, 1)),
        ("2026-08-01 10:15:00", date(2026, 8, 1)),
        ("01/08/2026 10:15 PM", date(2026, 8, 1)),
        ("13/08/2026", date(2026, 8, 13)),  # unambiguous day-first
        ("08/13/2026", date(2026, 8, 13)),  # only valid month-first, falls back
    ],
)
def test_parse_date_handles_common_formats(text, expected):
    assert parse_date(text) == expected


@pytest.mark.parametrize("text", ["", "not a date", "31/02/2026", "01/01/1850", "01/01/2999"])
def test_parse_date_rejects_garbage_and_implausible_dates(text):
    assert parse_date(text) is None


# --- messy CSV structure ---


def test_header_row_not_on_first_line_is_found():
    raw = (
        b"HDFC Bank Statement\n"
        b"Account: XXXX1234\n"
        b"Period: 01/08/2026 to 31/08/2026\n"
        b"\n"
        b"Date,Narration,Withdrawal Amt,Deposit Amt\n"
        b"01/08/2026,UPI-Swiggy,450.00,\n"
        b"02/08/2026,Salary,,55000.00\n"
    )
    preview = build_preview(raw)
    assert preview.header_row == 3  # index among non-blank rows (the blank line isn't counted)
    assert preview.columns == ["Date", "Narration", "Withdrawal Amt", "Deposit Amt"]
    assert preview.total_rows == 2
    assert preview.suggested_mapping.is_complete()

    rows, skipped = normalize_rows(raw, preview.suggested_mapping)
    assert skipped == 0
    assert [r.amount_minor for r in rows] == [-45000, 5500000]


def test_semicolon_and_tab_delimiters_are_detected():
    for delimiter in (b";", b"\t"):
        raw = delimiter.join([b"Date", b"Description", b"Amount"]) + b"\n"
        raw += delimiter.join([b"01/08/2026", b"Coffee", b"-250.00"]) + b"\n"
        preview = build_preview(raw)
        assert preview.columns == ["Date", "Description", "Amount"]
        assert preview.total_rows == 1


def test_blank_rows_are_ignored_and_not_counted_as_skipped():
    raw = b"Date,Description,Amount\n\n01/08/2026,Coffee,-250\n,,\n   \n02/08/2026,Tea,-50\n"
    mapping = ColumnMapping(date="Date", description="Description", amount="Amount")
    rows, skipped = normalize_rows(raw, mapping)
    assert skipped == 0
    assert [r.description for r in rows] == ["Coffee", "Tea"]
    # source_row_index counts data rows only, so a category override aimed at
    # row 1 still lands on "Tea" regardless of blank lines.
    assert [r.source_row_index for r in rows] == [0, 1]


def test_currency_symbols_and_dr_cr_suffixes_in_signed_amount_column():
    raw = (
        b'Date,Description,Amount\n'
        b'01/08/2026,A,"\xe2\x82\xb91,200.00 Dr"\n'
        b'02/08/2026,B,"\xe2\x82\xb92,000.00 Cr"\n'
        b'03/08/2026,C,Rs. -75\n'
    )
    mapping = ColumnMapping(date="Date", description="Description", amount="Amount")
    rows, skipped = normalize_rows(raw, mapping)
    assert skipped == 0
    assert [r.amount_minor for r in rows] == [-120000, 200000, -7500]


def test_debit_credit_columns_tolerate_negative_debits_and_symbols():
    raw = b"Date,Narration,Debit,Credit\n01/08/2026,Uber,-180.50,\n02/08/2026,Refund,,\xe2\x82\xb9100.00\n"
    mapping = ColumnMapping(date="Date", description="Narration", debit="Debit", credit="Credit")
    rows, skipped = normalize_rows(raw, mapping)
    assert skipped == 0
    assert [r.amount_minor for r in rows] == [-18050, 10000]


def test_zero_amount_rows_are_skipped():
    raw = b"Date,Description,Amount\n01/08/2026,Fee waived,0.00\n01/08/2026,Real,-10\n"
    mapping = ColumnMapping(date="Date", description="Description", amount="Amount")
    rows, skipped = normalize_rows(raw, mapping)
    assert skipped == 1
    assert len(rows) == 1


def test_non_utf8_statement_is_decoded():
    raw = "Date,Description,Amount\n01/08/2026,Café Coffee,-250\n".encode("cp1252")
    preview = build_preview(raw)
    assert preview.sample_rows[0]["Description"] == "Café Coffee"


@pytest.mark.parametrize(
    "raw",
    [
        b"PK\x03\x04" + b"\x00" * 50,  # xlsx
        b"%PDF-1.7 something",
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 20,
        b"Date,Amount\x00\x00\x00 binary junk",
        b"   \n  ",
    ],
)
def test_non_csv_uploads_get_a_clear_error(raw):
    with pytest.raises(CsvFormatError):
        build_preview(raw)


def test_validate_mapping_rejects_unknown_columns_and_incomplete_mappings():
    columns = ["Date", "Description", "Amount"]
    with pytest.raises(CsvFormatError):
        validate_mapping(columns, ColumnMapping(date="Nope", description="Description", amount="Amount"))
    with pytest.raises(CsvFormatError):
        validate_mapping(columns, ColumnMapping(date="Date", description="Description"))
    validate_mapping(columns, ColumnMapping(date="Date", description="Description", amount="Amount"))


# --- duplicates are flagged, never dropped ---


def _add_txn(db, user_id, d, amount, description):
    db.add(
        Transaction(
            user_id=user_id,
            date=d,
            description=description,
            raw_description=description,
            amount_minor=amount,
            category_confirmed=False,
            source="manual",
        )
    )
    db.commit()


def test_flag_duplicates_distinguishes_existing_from_in_file(db_session):
    user_id = _user_id()
    _add_txn(db_session, user_id, date(2026, 8, 1), -25000, "FlagCoffee")

    keys = [
        (date(2026, 8, 1), -25000, "FlagCoffee"),  # already in account
        (date(2026, 8, 2), -100, "FlagTea"),  # new
        (date(2026, 8, 2), -100, "FlagTea"),  # repeats the row above
    ]
    assert flag_duplicates(db_session, keys, user_id) == ["existing", None, "in_file"]


def test_flag_duplicates_is_scoped_per_user(db_session):
    other_user, me = _user_id(), _user_id()
    _add_txn(db_session, other_user, date(2026, 8, 1), -25000, "ScopedCoffee")
    assert flag_duplicates(db_session, [(date(2026, 8, 1), -25000, "ScopedCoffee")], me) == [None]


def test_build_review_rows_returns_every_row_with_flags(db_session):
    user_id = _user_id()
    _add_txn(db_session, user_id, date(2026, 8, 1), -25000, "ReviewCoffee")
    raw = (
        b"Date,Description,Amount\n"
        b"01/08/2026,ReviewCoffee,-250.00\n"
        b"02/08/2026,ReviewNew,-100.00\n"
        b"02/08/2026,ReviewNew,-100.00\n"
        b"garbage,Bad row,-1\n"
    )
    columns = ["Date", "Description", "Amount"]
    mapping = ColumnMapping(date="Date", description="Description", amount="Amount")

    rows, unparseable = build_review_rows(db_session, raw, mapping, user_id, columns)

    assert unparseable == 1
    assert len(rows) == 3  # nothing was dropped
    assert [r.duplicate for r in rows] == ["existing", None, "in_file"]
    assert [r.row_id for r in rows] == [0, 1, 2]


# --- bulk save ---


def test_insert_reviewed_rows_skips_flagged_duplicates_unless_allowed(db_session):
    user_id = _user_id()
    _add_txn(db_session, user_id, date(2026, 8, 1), -25000, "BulkCoffee")

    rows = [
        BulkRow(date=date(2026, 8, 1), description="BulkCoffee", amount_minor=-25000),  # duplicate, not allowed
        BulkRow(date=date(2026, 8, 1), description="BulkCoffee", amount_minor=-25000, allow_duplicate=True),
        BulkRow(date=date(2026, 8, 3), description="BulkNew", amount_minor=-500),
    ]
    inserted, skipped = insert_reviewed_rows(db_session, rows, "csv", user_id)
    # Both BulkCoffee rows match the existing one, so the unticked one is
    # skipped and the ticked one is kept.
    assert (inserted, skipped) == (2, 1)

    saved = db_session.query(Transaction).filter(Transaction.user_id == user_id).all()
    assert len(saved) == 3
    assert {t.source for t in saved if t.description == "BulkNew"} == {"csv"}


def test_untouched_category_suggestion_is_not_marked_confirmed(db_session):
    user_id = _user_id()
    category = Category(name=f"BulkCat{uuid.uuid4().hex[:6]}", is_system=False, user_id=user_id)
    db_session.add(category)
    db_session.commit()

    rows = [
        BulkRow(date=date(2026, 8, 4), description="SuggestedOnly", amount_minor=-100, category=category.name),
        BulkRow(
            date=date(2026, 8, 4),
            description="UserPicked",
            amount_minor=-200,
            category=category.name,
            category_edited=True,
        ),
    ]
    insert_reviewed_rows(db_session, rows, "screenshot", user_id)

    by_desc = {t.description: t for t in db_session.query(Transaction).filter(Transaction.user_id == user_id)}
    assert by_desc["SuggestedOnly"].category_id == category.id
    assert by_desc["SuggestedOnly"].category_confirmed is False  # a guess stays a guess
    assert by_desc["UserPicked"].category_confirmed is True
    assert by_desc["UserPicked"].source == "screenshot"


def test_unknown_category_name_falls_back_to_auto_categorization(db_session):
    user_id = _user_id()
    rows = [BulkRow(date=date(2026, 8, 5), description="Swiggy order", amount_minor=-300, category="NoSuchCategory")]
    inserted, _ = insert_reviewed_rows(db_session, rows, "csv", user_id)
    assert inserted == 1  # saved, not rejected


# --- endpoints ---


def test_bulk_endpoint_requires_auth(client):
    res = client.post("/transactions/bulk", json={"source": "csv", "rows": []})
    assert res.status_code == 401


def test_bulk_endpoint_saves_rows_for_the_logged_in_user(auth_client, test_user, db_session):
    desc = f"EndpointBulk{uuid.uuid4().hex[:6]}"
    res = auth_client.post(
        "/transactions/bulk",
        json={"source": "csv", "rows": [{"date": "2026-08-06", "description": desc, "amount_minor": -1234}]},
    )
    assert res.status_code == 201
    assert res.json() == {"inserted": 1, "duplicates_skipped": 0}

    saved = db_session.query(Transaction).filter(Transaction.user_id == test_user.id, Transaction.description == desc)
    assert saved.count() == 1

    # Same row again is now a duplicate and is skipped.
    res = auth_client.post(
        "/transactions/bulk",
        json={"source": "csv", "rows": [{"date": "2026-08-06", "description": desc, "amount_minor": -1234}]},
    )
    assert res.json() == {"inserted": 0, "duplicates_skipped": 1}


@pytest.mark.parametrize(
    "row",
    [
        {"date": "2026-08-06", "description": "x", "amount_minor": 0},
        {"date": "2026-08-06", "description": "   ", "amount_minor": -5},
        {"date": "not-a-date", "description": "x", "amount_minor": -5},
        {"date": "2026-08-06", "description": "x", "amount_minor": 10**13},
    ],
)
def test_bulk_endpoint_rejects_invalid_rows(auth_client, row):
    res = auth_client.post("/transactions/bulk", json={"source": "csv", "rows": [row]})
    assert res.status_code == 422


def test_bulk_endpoint_rejects_empty_and_unknown_source(auth_client):
    assert auth_client.post("/transactions/bulk", json={"source": "csv", "rows": []}).status_code == 422
    row = {"date": "2026-08-06", "description": "x", "amount_minor": -5}
    assert auth_client.post("/transactions/bulk", json={"source": "manual", "rows": [row]}).status_code == 422


def test_review_endpoint_round_trip_with_corrected_mapping(auth_client):
    raw = b"Posted,Memo,Sum\n01/08/2026,ReviewEndpointCoffee,-250.00\n02/08/2026,ReviewEndpointTea,-40\n"
    token = staging.stage(raw)

    bad = auth_client.post(
        "/transactions/upload/review",
        json={"upload_token": token, "mapping": {"date": "Nope", "description": "Memo", "amount": "Sum"}},
    )
    assert bad.status_code == 400

    ok = auth_client.post(
        "/transactions/upload/review",
        json={"upload_token": token, "mapping": {"date": "Posted", "description": "Memo", "amount": "Sum"}},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert [r["description"] for r in body["rows"]] == ["ReviewEndpointCoffee", "ReviewEndpointTea"]
    assert body["rows"][0]["amount_minor"] == -25000
    assert body["unparseable_skipped"] == 0


def test_review_endpoint_expired_token_and_unreadable_columns(auth_client):
    expired = auth_client.post(
        "/transactions/upload/review",
        json={"upload_token": "nope", "mapping": {"date": "a", "description": "b", "amount": "c"}},
    )
    assert expired.status_code == 400

    token = staging.stage(b"Date,Description,Amount\nnot-a-date,x,not-a-number\n")
    res = auth_client.post(
        "/transactions/upload/review",
        json={"upload_token": token, "mapping": {"date": "Date", "description": "Description", "amount": "Amount"}},
    )
    assert res.status_code == 400
    assert "No rows could be read" in res.json()["detail"]


def test_preview_endpoint_gives_friendly_error_for_excel_upload(auth_client):
    res = auth_client.post(
        "/transactions/upload/preview", files={"file": ("stmt.xlsx", b"PK\x03\x04" + b"\x00" * 30, "application/zip")}
    )
    assert res.status_code == 400
    assert "Excel" in res.json()["detail"]


# --- multi-transaction screenshot extraction ---

TEST_USER_ID = "11111111-1111-1111-1111-111111111111"


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=(200, 50, 50)).save(buf, format="PNG")
    return buf.getvalue()


def _item(**overrides):
    base = {
        "is_transaction": True,
        "amount": 450.0,
        "currency": "INR",
        "direction": "debit",
        "merchant": "Blue Bottle Coffee",
        "datetime": "2026-08-08T10:15:00",
        "reference": None,
        "category": "Food",
        "confidence": {"amount": 0.95, "merchant": 0.9, "category": 0.8},
        "unreadable_fields": [],
        "notes": None,
    }
    return {**base, **overrides}


class _FakeProvider:
    def __init__(self, result=None, error=None):
        self._result, self._error = result, error
        self.max_tokens = None

    def analyze_image(self, *args, max_tokens=1024, **kwargs):
        self.max_tokens = max_tokens
        if self._error:
            raise self._error
        return self._result


def test_extract_transactions_returns_every_row_and_asks_for_a_big_token_budget(db_session, monkeypatch):
    batch = ExtractionBatch.model_validate(
        {"transactions": [_item(merchant="A"), _item(merchant="B", direction="credit")], "notes": None}
    )
    provider = _FakeProvider(batch)
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: provider)

    result = extract_transactions(db_session, _png_bytes(), TEST_USER_ID)

    assert [t.merchant for t in result.transactions] == ["A", "B"]
    assert provider.max_tokens > 1024  # a long statement would truncate at the default


def test_extract_transactions_drops_non_transactions_and_unknown_categories(db_session, monkeypatch):
    batch = ExtractionBatch.model_validate(
        {
            "transactions": [
                _item(merchant="Real", category="TotallyMadeUpCategory"),
                _item(is_transaction=False, merchant=None, amount=None),
            ]
        }
    )
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: _FakeProvider(batch))

    result = extract_transactions(db_session, _png_bytes(), TEST_USER_ID)

    assert len(result.transactions) == 1
    assert result.transactions[0].category is None
    assert "category" in result.transactions[0].unreadable_fields


def test_extract_transactions_empty_image_returns_empty_list_with_note(db_session, monkeypatch):
    batch = ExtractionBatch.model_validate({"transactions": [], "notes": "no transaction detected"})
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: _FakeProvider(batch))

    result = extract_transactions(db_session, _png_bytes(), TEST_USER_ID)

    assert result.transactions == []
    assert result.notes == "no transaction detected"


def test_extract_transactions_bad_upload_never_calls_the_model(db_session, monkeypatch):
    def _boom(purpose):
        raise AssertionError("provider must not be built for an invalid upload")

    monkeypatch.setattr("app.ai.extraction.get_provider", _boom)
    with pytest.raises(ExtractionFailedError):
        extract_transactions(db_session, b"not an image", TEST_USER_ID)


def test_extract_transactions_provider_outage_is_a_clean_error(db_session, monkeypatch):
    provider = _FakeProvider(error=LLMUnavailableError("simulated outage"))
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: provider)
    with pytest.raises(ExtractionFailedError):
        extract_transactions(db_session, _png_bytes(), TEST_USER_ID)


def test_extract_batch_endpoint_handles_failure_without_a_500(auth_client, monkeypatch):
    provider = _FakeProvider(error=LLMUnavailableError("simulated outage"))
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: provider)
    res = auth_client.post("/transactions/extract-batch", files={"file": ("a.png", _png_bytes(), "image/png")})
    assert res.status_code == 422
    assert "try again" in res.json()["detail"].lower()


def test_extract_batch_endpoint_serializes_datetime_alias(auth_client, monkeypatch):
    batch = ExtractionBatch.model_validate({"transactions": [_item()]})
    monkeypatch.setattr("app.ai.extraction.get_provider", lambda purpose: _FakeProvider(batch))
    res = auth_client.post("/transactions/extract-batch", files={"file": ("a.png", _png_bytes(), "image/png")})
    assert res.status_code == 200
    assert res.json()["transactions"][0]["datetime"] == "2026-08-08T10:15:00"
