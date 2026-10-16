"""Adding an expense, end to end: validation (amount / date / description /
category), field-level errors, duplicate protection, rollback on database
failure, authorization, test mode, and the CSV-export injection guard."""
import logging
import threading
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.core.validation import (
    MAX_AMOUNT_MINOR,
    MoneyError,
    check_txn_date,
    clean_description,
    latest_allowed_txn_date,
    parse_money_to_minor,
)
from app.main import app
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User


def today() -> date:
    return datetime.now(timezone.utc).date()


def body(**overrides):
    base = {"date": today().isoformat(), "description": "Lunch at the canteen", "amount_minor": -25000}
    return {**base, **overrides}


def error_fields(response) -> dict[str, str]:
    """{field: message} from a FastAPI-shaped 422."""
    return {e["loc"][-1]: e["msg"] for e in response.json()["detail"]}


def make_user(db: Session) -> User:
    unique = uuid.uuid4().hex[:8]
    user = User(google_sub=f"exp-{unique}", email=f"exp-{unique}@example.com", name="Exp User")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def client_for(user: User) -> TestClient:
    c = TestClient(app)
    c.cookies.set("fp_access", create_access_token(user))
    return c


def count_txns(db: Session, user_id: str) -> int:
    db.expire_all()
    return db.query(Transaction).filter(Transaction.user_id == user_id).count()


def system_category_id(client: TestClient, name: str) -> str:
    return next(c["id"] for c in client.get("/categories").json() if c["name"] == name and c["is_system"])


# --- money parsing (unit) -----------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [
        ("1,200.50", 120050),
        ("-1,200.50", -120050),
        ("1200.5", 120050),
        ("₹ 450", 45000),
        ("Rs. 99.99", 9999),
        ("12,00,000", 120000000),  # Indian grouping
        (" -75 ", -7500),
        ("+5", 500),
        (1200.5, 120050),
        (5, 500),
        (-0.1, -10),
        ("20000000", MAX_AMOUNT_MINOR),  # the maximum itself is allowed
    ],
)
def test_parse_money_to_minor_valid(value, expected):
    assert parse_money_to_minor(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "   ", "abc", "NaN", "Infinity", "-inf", "1e5", "1.005", "1,2,3", "1200,50", "12.3.4", "0", "0.00", "-0",
     "20000000.01", "99999999999999999999", None, True, float("nan"), float("inf"), 0.1 + 0.2, [], {}],
)
def test_parse_money_to_minor_invalid(value):
    with pytest.raises(MoneyError):
        parse_money_to_minor(value)


def test_money_uses_decimal_not_float():
    # 1.15 * 100 == 114.99999999999999 in binary floating point.
    assert parse_money_to_minor("1.15") == 115
    assert parse_money_to_minor(1.15) == 115
    assert parse_money_to_minor("0.07") == 7


# --- description cleaning (unit) ---------------------------------------------


def test_clean_description_normalises_whitespace_and_controls():
    assert clean_description("  padded \n\t lunch\x00\x07  ") == "padded lunch"
    assert clean_description("a‮b⁦c") == "abc"  # bidi overrides stripped


def test_clean_description_keeps_unicode_and_normalises_to_nfc():
    assert clean_description("Café ☕ 日本語 ₹ 👨‍👩‍👧") == "Café ☕ 日本語 ₹ 👨‍👩‍👧"
    assert clean_description("Café") == "Café"


@pytest.mark.parametrize("text", ["", "   ", "\n\t", "\x00\x07", "x" * 256, "\ud800"])
def test_clean_description_rejects(text):
    with pytest.raises(ValueError):
        clean_description(text)


def test_date_window_boundaries():
    pinned = date(2026, 6, 15)
    assert check_txn_date(pinned) == pinned
    assert check_txn_date(date(1990, 1, 1)) == date(1990, 1, 1)
    with pytest.raises(ValueError):
        check_txn_date(date(1989, 12, 31))
    assert latest_allowed_txn_date(pinned) == date(2026, 6, 16)  # one day of timezone grace


# --- a valid expense ----------------------------------------------------------


def test_valid_expense_is_saved_for_the_logged_in_user(auth_client, test_user, db_session):
    res = auth_client.post("/transactions", json=body(description="Swiggy dinner", amount_minor=-45050))
    assert res.status_code == 201
    data = res.json()
    assert data["amount_minor"] == -45050
    assert data["description"] == "Swiggy dinner"
    assert data["source"] == "manual"
    assert data["category_name"] is not None  # auto-categorized, never left blank

    db_session.expire_all()
    saved = db_session.get(Transaction, data["id"])
    assert saved.user_id == test_user.id
    assert saved.raw_description == "Swiggy dinner"


@pytest.mark.parametrize(
    "amount, expected",
    [("-1,200.50", -120050), ("1200.5", 120050), ("₹ 450", 45000), (-75.25, -7525), ("-12,00,000", -120000000)],
)
def test_amount_accepts_decimal_and_formatted_input(auth_client, amount, expected):
    res = auth_client.post("/transactions", json={"date": today().isoformat(), "description": f"amt {amount}", "amount": amount})
    assert res.status_code == 201, res.text
    assert res.json()["amount_minor"] == expected


def test_amount_at_the_maximum_is_accepted(auth_client):
    res = auth_client.post("/transactions", json=body(amount_minor=MAX_AMOUNT_MINOR, description="the biggest one"))
    assert res.status_code == 201


# --- amount validation --------------------------------------------------------


@pytest.mark.parametrize(
    "amount",
    ["", "   ", "abc", "NaN", "Infinity", "1e5", "1.005", "1,2,3", "0", "0.00", "20000000.01", "21,474,836.48"],
)
def test_invalid_amount_is_rejected_with_a_field_level_error(auth_client, amount):
    res = auth_client.post("/transactions", json={"date": today().isoformat(), "description": "x", "amount": amount})
    assert res.status_code == 422
    assert "amount" in error_fields(res)


@pytest.mark.parametrize("minor", [0, MAX_AMOUNT_MINOR + 1, 10**15, -(10**15)])
def test_invalid_amount_minor_is_rejected(auth_client, minor):
    res = auth_client.post("/transactions", json=body(amount_minor=minor))
    assert res.status_code == 422
    assert "amount_minor" in error_fields(res)


def test_missing_amount_is_rejected_on_the_amount_field(auth_client):
    res = auth_client.post("/transactions", json={"date": today().isoformat(), "description": "x"})
    assert res.status_code == 422
    assert error_fields(res).get("amount") == "Value error, Enter an amount."


def test_two_different_amounts_are_rejected(auth_client):
    res = auth_client.post("/transactions", json=body(amount="-5", amount_minor=-600))
    assert res.status_code == 422


def test_non_numeric_amount_minor_is_rejected(auth_client):
    for bad in ("abc", 12.5, None, True):
        res = auth_client.post("/transactions", json=body(amount_minor=bad))
        assert res.status_code == 422, bad


# --- date validation ----------------------------------------------------------


def test_today_and_tomorrow_are_accepted_for_timezone_grace(auth_client):
    assert auth_client.post("/transactions", json=body(description="today")).status_code == 201
    tomorrow = (today() + timedelta(days=1)).isoformat()
    assert auth_client.post("/transactions", json=body(description="tomorrow", date=tomorrow)).status_code == 201


@pytest.mark.parametrize("bad_date", [(today() + timedelta(days=30)).isoformat(), "2999-01-01", "1989-12-31", "1700-01-01"])
def test_out_of_range_dates_are_rejected(auth_client, bad_date):
    res = auth_client.post("/transactions", json=body(date=bad_date))
    assert res.status_code == 422
    assert "date" in error_fields(res)


@pytest.mark.parametrize("bad_date", ["", "31-02-2026", "2026-02-31", "yesterday", None, 20260101])
def test_malformed_dates_are_rejected(auth_client, bad_date):
    assert auth_client.post("/transactions", json=body(date=bad_date)).status_code == 422


def test_missing_date_is_rejected(auth_client):
    res = auth_client.post("/transactions", json={"description": "x", "amount_minor": -100})
    assert res.status_code == 422
    assert "date" in error_fields(res)


# --- description validation / injection --------------------------------------


@pytest.mark.parametrize("text", ["", "     ", "\n\t  ", "\x00\x07", "x" * 256])
def test_bad_descriptions_are_rejected(auth_client, text):
    res = auth_client.post("/transactions", json=body(description=text))
    assert res.status_code == 422
    assert "description" in error_fields(res)


def test_description_is_trimmed_and_cleaned_before_saving(auth_client):
    res = auth_client.post("/transactions", json=body(description="  padded \n\t lunch\x00  "))
    assert res.status_code == 201
    assert res.json()["description"] == "padded lunch"


def test_description_at_the_limit_and_unicode_are_accepted(auth_client):
    assert auth_client.post("/transactions", json=body(description="y" * 255)).status_code == 201
    res = auth_client.post("/transactions", json=body(description="Café ☕ 日本語 ₹ 👨‍👩‍👧"))
    assert res.status_code == 201
    assert res.json()["description"] == "Café ☕ 日本語 ₹ 👨‍👩‍👧"


def test_sql_and_html_in_description_are_stored_as_inert_text(auth_client, test_user, db_session):
    nasty = "Robert'); DROP TABLE transactions;--"
    xss = "<script>alert(1)</script>"
    assert auth_client.post("/transactions", json=body(description=nasty)).status_code == 201
    assert auth_client.post("/transactions", json=body(description=xss, amount_minor=-26000)).status_code == 201

    listing = auth_client.get("/transactions").json()  # the table still exists and is queryable
    descriptions = {t["description"] for t in listing}
    assert nasty in descriptions and xss in descriptions
    assert count_txns(db_session, test_user.id) >= 2


def test_search_treats_the_term_as_data_not_sql(auth_client):
    res = auth_client.get("/transactions", params={"search": "' OR 1=1 --"})
    assert res.status_code == 200
    assert res.json() == []


# --- category ------------------------------------------------------------------


def test_unknown_category_is_a_field_level_error(auth_client, db_session, test_user):
    res = auth_client.post("/transactions", json=body(category_id="00000000-0000-0000-0000-000000000000"))
    assert res.status_code == 422
    assert error_fields(res) == {"category_id": "That category doesn't exist."}
    assert count_txns(db_session, test_user.id) == 0


def test_another_users_category_is_rejected_without_leaking_it(auth_client, db_session, test_user):
    other = make_user(db_session)
    secret = Category(name=f"Secret-{uuid.uuid4().hex[:6]}", user_id=other.id, is_system=False)
    db_session.add(secret)
    db_session.commit()

    res = auth_client.post("/transactions", json=body(category_id=secret.id))

    assert res.status_code == 422
    assert error_fields(res) == {"category_id": "That category doesn't exist."}  # same as a nonexistent id
    assert secret.name not in res.text
    assert count_txns(db_session, test_user.id) == 0


def test_own_custom_and_system_categories_are_accepted(auth_client, test_user, db_session):
    mine = auth_client.post("/categories", json={"name": f"Pets-{uuid.uuid4().hex[:5]}"}).json()
    res = auth_client.post("/transactions", json=body(category_id=mine["id"], description="vet visit"))
    assert res.status_code == 201
    assert res.json()["category_name"] == mine["name"]
    assert res.json()["category_confirmed"] is True

    food = system_category_id(auth_client, "Food")
    res = auth_client.post("/transactions", json=body(category_id=food, description="groceries", amount_minor=-9900))
    assert res.status_code == 201 and res.json()["category_name"] == "Food"


def test_auto_categorization_falls_back_to_other_when_unsure(auth_client):
    res = auth_client.post("/transactions", json=body(description="Zzq Qwerty xyzzy 9981"))
    assert res.status_code == 201
    assert res.json()["category_name"] == "Other"
    assert res.json()["category_confirmed"] is False  # a guess is never "confirmed"


def test_a_crashing_categorizer_still_saves_with_the_fallback(auth_client, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("model exploded")

    monkeypatch.setattr("app.categorization.service.categorize", boom)
    res = auth_client.post("/transactions", json=body(description="anything at all"))
    assert res.status_code == 201
    assert res.json()["category_name"] == "Other"


def test_updating_to_another_users_category_is_rejected(auth_client, db_session):
    other = make_user(db_session)
    secret = Category(name=f"Secret-{uuid.uuid4().hex[:6]}", user_id=other.id, is_system=False)
    db_session.add(secret)
    db_session.commit()
    txn_id = auth_client.post("/transactions", json=body()).json()["id"]

    res = auth_client.patch(f"/transactions/{txn_id}", json={"category_id": secret.id})
    assert res.status_code == 422
    assert error_fields(res) == {"category_id": "That category doesn't exist."}


def test_empty_string_category_is_rejected_but_null_clears_it(auth_client):
    food = system_category_id(auth_client, "Food")
    txn_id = auth_client.post("/transactions", json=body(category_id=food, description="Clearable")).json()["id"]

    assert auth_client.patch(f"/transactions/{txn_id}", json={"category_id": ""}).status_code == 422  # not a real id
    cleared = auth_client.patch(f"/transactions/{txn_id}", json={"category_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["category_id"] is None


@pytest.mark.parametrize("patch", [{"description": "   "}, {"amount_minor": 0}, {"date": "2999-01-01"}, {"amount_minor": 10**15}])
def test_updates_share_the_same_validation(auth_client, patch):
    txn_id = auth_client.post("/transactions", json=body()).json()["id"]
    assert auth_client.patch(f"/transactions/{txn_id}", json=patch).status_code == 422


# --- duplicates ------------------------------------------------------------------


def test_identical_submission_is_flagged_not_silently_saved_twice(auth_client, test_user, db_session):
    first = auth_client.post("/transactions", json=body(description="Double tap coffee"))
    assert first.status_code == 201

    second = auth_client.post("/transactions", json=body(description="Double tap coffee"))
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert detail["code"] == "possible_duplicate"
    assert detail["existing_id"] == first.json()["id"]
    assert count_txns(db_session, test_user.id) == 1


def test_user_can_confirm_a_flagged_duplicate_is_real(auth_client, test_user, db_session):
    auth_client.post("/transactions", json=body(description="Two chai in a row"))
    again = auth_client.post("/transactions", json=body(description="Two chai in a row", allow_duplicate=True))
    assert again.status_code == 201
    assert count_txns(db_session, test_user.id) == 2


def test_different_amount_date_or_description_is_not_a_duplicate(auth_client):
    auth_client.post("/transactions", json=body(description="Not dupes"))
    assert auth_client.post("/transactions", json=body(description="Not dupes", amount_minor=-25001)).status_code == 201
    yesterday = (today() - timedelta(days=1)).isoformat()
    assert auth_client.post("/transactions", json=body(description="Not dupes", date=yesterday)).status_code == 201
    assert auth_client.post("/transactions", json=body(description="Not dupes 2")).status_code == 201


def test_duplicate_window_expires(auth_client, test_user, db_session):
    first = auth_client.post("/transactions", json=body(description="Old identical one")).json()
    stored = db_session.get(Transaction, first["id"])
    stored.created_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    assert auth_client.post("/transactions", json=body(description="Old identical one")).status_code == 201


def test_duplicate_check_is_per_user(auth_client, db_session):
    other_client = client_for(make_user(db_session))
    assert auth_client.post("/transactions", json=body(description="Same for both")).status_code == 201
    assert other_client.post("/transactions", json=body(description="Same for both")).status_code == 201


def test_simultaneous_identical_requests_save_exactly_one(auth_client, test_user, db_session):
    token = auth_client.cookies.get("fp_access")
    results: list[int] = []

    def submit():
        c = TestClient(app)
        c.cookies.set("fp_access", token)
        results.append(c.post("/transactions", json=body(description="Race condition latte")).status_code)

    threads = [threading.Thread(target=submit) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == [201, 409, 409, 409, 409]
    assert count_txns(db_session, test_user.id) == 1


# --- reliability: database failure and rollback ----------------------------------


def _failing_commit(secret: str):
    def commit(self):
        raise OperationalError("INSERT INTO transactions ...", {"description": secret}, Exception("disk I/O error"))

    return commit


def test_database_failure_rolls_back_and_returns_a_clean_error(auth_client, test_user, db_session, monkeypatch, caplog):
    secret = "SECRET-MERCHANT-DO-NOT-LOG"
    caplog.set_level(logging.INFO, logger="finpilot.transactions")
    monkeypatch.setattr(Session, "commit", _failing_commit(secret))

    res = auth_client.post("/transactions", json=body(description=secret, amount_minor=-777700))

    assert res.status_code == 500
    assert res.json() == {"detail": "Couldn't save the transaction. Nothing was changed — please try again."}
    assert secret not in res.text and "INSERT" not in res.text  # no SQL / parameters leak to the client

    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "OperationalError" in logged  # failures are logged...
    assert secret not in logged and "777700" not in logged and "disk I/O" not in logged  # ...without details

    monkeypatch.undo()
    assert count_txns(db_session, test_user.id) == 0  # nothing half-saved
    # and the app is healthy afterwards: the same request now works
    assert auth_client.post("/transactions", json=body(description=secret)).status_code == 201


def test_retraining_failure_does_not_fail_an_already_saved_expense(auth_client, test_user, db_session, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("sklearn blew up")

    monkeypatch.setattr("app.routers.transactions.classifier.train", boom)
    food = system_category_id(auth_client, "Food")  # a picked category triggers retraining

    res = auth_client.post("/transactions", json=body(description="Retrain boom", category_id=food))

    assert res.status_code == 201  # the row is saved, so the client must not be told it failed
    assert count_txns(db_session, test_user.id) == 1


def test_update_and_delete_also_roll_back_on_database_failure(auth_client, db_session, monkeypatch):
    txn_id = auth_client.post("/transactions", json=body(description="To be edited")).json()["id"]
    monkeypatch.setattr(Session, "commit", _failing_commit("x"))

    patched = auth_client.patch(f"/transactions/{txn_id}", json={"description": "renamed"})
    deleted = auth_client.delete(f"/transactions/{txn_id}")
    monkeypatch.undo()

    assert patched.status_code == 500 and deleted.status_code == 500
    db_session.expire_all()
    still_there = db_session.get(Transaction, txn_id)
    assert still_there is not None and still_there.description == "To be edited"


# --- authorization & test mode -----------------------------------------------------


def test_adding_requires_login(client):
    assert client.post("/transactions", json=body()).status_code == 401


def test_expense_is_tied_to_the_caller_and_invisible_to_others(auth_client, test_user, db_session):
    other = make_user(db_session)
    other_client = client_for(other)
    mine = auth_client.post("/transactions", json=body(description="Only mine")).json()

    assert db_session.get(Transaction, mine["id"]).user_id == test_user.id
    assert "Only mine" not in {t["description"] for t in other_client.get("/transactions").json()}


def test_one_user_cannot_edit_or_delete_anothers_expense(auth_client, db_session):
    other_client = client_for(make_user(db_session))
    mine = auth_client.post("/transactions", json=body(description="Hands off")).json()

    assert other_client.patch(f"/transactions/{mine['id']}", json={"description": "hacked"}).status_code == 404
    assert other_client.delete(f"/transactions/{mine['id']}").status_code == 404
    assert any(t["description"] == "Hands off" for t in auth_client.get("/transactions").json())


def test_client_supplied_user_id_is_ignored(auth_client, test_user, db_session):
    other = make_user(db_session)
    res = auth_client.post("/transactions", json=body(description="Mass assignment", user_id=other.id))
    assert res.status_code == 201
    assert db_session.get(Transaction, res.json()["id"]).user_id == test_user.id


def test_test_mode_adds_to_the_demo_account_and_never_touches_real_data(auth_client):
    real = auth_client.post("/transactions", json=body(description="REAL salary entry")).json()

    assert auth_client.post("/api/demo/enable").status_code == 200
    in_test_mode = auth_client.post("/transactions", json=body(description="TESTMODE entry", amount_minor=-1111))
    assert in_test_mode.status_code == 201
    descriptions = {t["description"] for t in auth_client.get("/transactions").json()}
    assert "TESTMODE entry" in descriptions and "REAL salary entry" not in descriptions

    assert auth_client.post("/api/demo/disable").status_code == 200
    descriptions = {t["description"] for t in auth_client.get("/transactions").json()}
    assert "REAL salary entry" in descriptions
    assert "TESTMODE entry" not in descriptions  # test-mode data didn't leak into the real account
    assert any(t["id"] == real["id"] for t in auth_client.get("/transactions").json())


# --- bulk save (CSV / screenshot) ----------------------------------------------------


def bulk(rows, source="csv"):
    return {"source": source, "rows": rows}


def bulk_row(**overrides):
    return {"date": today().isoformat(), "description": "Bulk item", "amount_minor": -5000, **overrides}


@pytest.mark.parametrize(
    "row, field",
    [
        (bulk_row(amount_minor=MAX_AMOUNT_MINOR + 1), "amount_minor"),
        (bulk_row(amount_minor=10**12), "amount_minor"),  # used to be allowed; overflows a Postgres INTEGER
        (bulk_row(date="2999-01-01"), "date"),
        (bulk_row(date="1700-01-01"), "date"),
        (bulk_row(description="  \x00  "), "description"),
        (bulk_row(amount_minor=0), "amount_minor"),
    ],
)
def test_bulk_rows_share_the_same_validation(auth_client, row, field):
    res = auth_client.post("/transactions/bulk", json=bulk([row]))
    assert res.status_code == 422
    assert field in error_fields(res)


def test_bulk_cleans_descriptions_and_falls_back_to_other(auth_client):
    res = auth_client.post("/transactions/bulk", json=bulk([bulk_row(description="  Zzq\tQwerty xyzzy\x00 7731 ")]))
    assert res.status_code == 201
    saved = next(t for t in auth_client.get("/transactions").json() if "Qwerty" in t["description"])
    assert saved["description"] == "Zzq Qwerty xyzzy 7731"
    assert saved["category_name"] == "Other"


def test_bulk_failure_is_all_or_nothing(auth_client, test_user, db_session, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="finpilot.ingestion")
    rows = [bulk_row(description=f"atomic {i}", amount_minor=-100 - i) for i in range(4)]
    monkeypatch.setattr(Session, "commit", _failing_commit("x"))

    res = auth_client.post("/transactions/bulk", json=bulk(rows))
    monkeypatch.undo()

    assert res.status_code == 500
    assert res.json() == {"detail": "Couldn't save these transactions. Nothing was added — please try again."}
    assert count_txns(db_session, test_user.id) == 0
    assert "OperationalError" in " ".join(r.getMessage() for r in caplog.records)
    assert auth_client.post("/transactions/bulk", json=bulk(rows)).json()["inserted"] == 4  # retry works


# --- CSV import parsing shares the limits --------------------------------------------


def test_csv_rows_beyond_the_amount_cap_or_in_the_future_are_skipped():
    from app.ingestion.csv_parser import ColumnMapping, normalize_rows

    raw = (
        "Date,Description,Amount\n"
        "01/08/2026,Fine,-100.00\n"
        "01/08/2026,Too big,-999999999.00\n"
        "01/08/2999,From the future,-5.00\n"
    ).encode()
    rows, skipped = normalize_rows(raw, ColumnMapping(date="Date", description="Description", amount="Amount"))
    assert [r.description for r in rows] == ["Fine"]
    assert skipped == 2


# --- CSV export injection -------------------------------------------------------------


def test_export_neutralises_spreadsheet_formulas_but_not_numbers(auth_client):
    auth_client.post("/transactions", json=body(description='=HYPERLINK("http://evil.example","x")', amount_minor=-12345))
    auth_client.post("/transactions", json=body(description="+SUM(A1:A9)", amount_minor=-22222))
    auth_client.post("/transactions", json=body(description="@cmd", amount_minor=-33333))
    auth_client.post("/transactions", json=body(description="Plain lunch", amount_minor=-44444))

    csv_text = auth_client.get("/reports/transactions/export.csv").text

    assert "'=HYPERLINK" in csv_text and ",=HYPERLINK" not in csv_text
    assert "'+SUM" in csv_text and "'@cmd" in csv_text
    assert "Plain lunch" in csv_text and "'Plain lunch" not in csv_text
    assert "-123.45" in csv_text  # real amounts keep their sign — only text cells are neutralised
