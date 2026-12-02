"""Email + password sign-in: registration, login, validation, account
isolation from Google/demo accounts, brute-force throttling, and the session
behaving exactly like a Google session afterwards."""
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import rate_limit, security
from app.core.passwords import hash_password, login_throttle, verify_password
from app.main import app
from app.models.user import User

PASSWORD = "correct horse"


@pytest.fixture(autouse=True)
def _clean_limiters():
    rate_limit._hits.clear()
    login_throttle.reset()
    yield
    rate_limit._hits.clear()
    login_throttle.reset()


def new_email() -> str:
    return f"panel-{uuid.uuid4().hex[:10]}@example.com"


def register(client, email=None, name="Asha Rao", password=PASSWORD):
    return client.post("/api/auth/register", json={"name": name, "email": email or new_email(), "password": password})


def login(client, email, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def fields(response) -> dict[str, str]:
    return {e["loc"][-1]: e["msg"] for e in response.json()["detail"]}


# --- registering ------------------------------------------------------------------


def test_register_creates_an_account_and_signs_it_in(client):
    email = new_email()
    res = register(client, email, name="  Asha   Rao ")

    assert res.status_code == 201
    body = res.json()
    assert body["email"] == email
    assert body["name"] == "Asha Rao"  # trimmed / collapsed
    assert body["auth_provider"] == "email"
    assert body["onboarding_status"] == "not_started"  # first-time users are sent to the quiz, like Google
    assert body["is_demo"] is False and body["picture_url"] is None
    assert "password" not in body and "password_hash" not in body

    # the session works straight away, with no extra step
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["email"] == email


def test_the_password_is_stored_hashed_never_in_plain_text(client, db_session):
    email = new_email()
    register(client, email, password="my secret pw")

    db_session.expire_all()
    user = db_session.query(User).filter(User.email == email).one()
    assert user.password_hash.startswith("$argon2id$")
    assert "my secret pw" not in user.password_hash
    assert user.google_sub.startswith("email-")
    assert verify_password(user.password_hash, "my secret pw")
    assert not verify_password(user.password_hash, "wrong")


def test_email_is_normalised_so_case_and_spaces_dont_create_duplicates(client):
    email = new_email()
    assert register(client, f"  {email.upper()}  ").status_code == 201
    assert register(TestClient(app), email).status_code == 409


def test_duplicate_email_is_rejected_with_a_helpful_message(client):
    email = new_email()
    register(client, email)
    again = register(TestClient(app), email, name="Someone Else")
    assert again.status_code == 409
    assert "already exists" in again.json()["detail"]


def test_an_email_already_used_by_a_google_account_cant_be_taken_over(client, db_session):
    email = new_email()
    db_session.add(User(google_sub=f"google-{uuid.uuid4().hex}", email=email, name="Real Google User"))
    db_session.commit()

    res = register(client, email)

    assert res.status_code == 409
    assert "Google" in res.json()["detail"]
    assert login(TestClient(app), email).status_code == 401  # and no password login was created for it


def test_demo_shadow_accounts_that_copy_an_email_dont_block_registering_it(client, db_session):
    email = new_email()  # test-mode shadow accounts reuse the real user's email
    db_session.add(User(google_sub=f"demo-shadow-{uuid.uuid4().hex}", email=email, name="Shadow", is_demo=True))
    db_session.commit()
    assert register(client, email).status_code == 201


@pytest.mark.parametrize(
    "payload, field",
    [
        ({"name": "A", "email": "not-an-email", "password": PASSWORD}, "email"),
        ({"name": "A", "email": "missing-at.example.com", "password": PASSWORD}, "email"),
        ({"name": "A", "email": "", "password": PASSWORD}, "email"),
        ({"name": "A", "email": "a@b.co", "password": "12345"}, "password"),
        ({"name": "A", "email": "a@b.co", "password": ""}, "password"),
        ({"name": "A", "email": "a@b.co", "password": "x" * 129}, "password"),
        ({"name": "", "email": "a@b.co", "password": PASSWORD}, "name"),
        ({"name": "   \n\t ", "email": "a@b.co", "password": PASSWORD}, "name"),
        ({"name": "x" * 81, "email": "a@b.co", "password": PASSWORD}, "name"),
        ({"email": "a@b.co", "password": PASSWORD}, "name"),
    ],
)
def test_invalid_registration_input_gets_a_field_level_error(client, payload, field):
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 422
    assert field in fields(res)


def test_password_length_boundaries(client):
    assert register(client, password="x" * 5).status_code == 422
    assert register(TestClient(app), password="x" * 6).status_code == 201
    assert register(TestClient(app), password="x" * 128).status_code == 201


def test_unicode_names_are_kept(client):
    assert register(client, name="अनन्या Sharma 日本").json()["name"] == "अनन्या Sharma 日本"


def test_simultaneous_signups_for_one_email_create_exactly_one_account(client):
    email = new_email()
    statuses: list[int] = []

    def go():
        statuses.append(register(TestClient(app), email).status_code)

    threads = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert sorted(statuses) == [201, 409, 409, 409, 409]


# --- signing in -------------------------------------------------------------------


def test_login_works_and_is_case_insensitive_on_the_email(client):
    email = new_email()
    register(client, email)

    other = TestClient(app)
    res = login(other, email.upper())

    assert res.status_code == 200
    assert res.json()["auth_provider"] == "email"
    assert other.get("/api/auth/me").status_code == 200


def test_signing_in_with_a_new_email_creates_the_account(client, db_session):
    email = new_email()
    response = login(client, email, "x")  # any password, no separate sign-up

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == email
    assert body["auth_provider"] == "email"
    assert client.get("/api/auth/me").json()["email"] == email

    stored = db_session.query(User).filter(User.email == email).one()
    assert stored.password_hash.startswith("$argon2")  # hashed, never the plain password


def test_the_new_account_is_named_after_the_email():
    from app.routers.auth import _name_from_email

    assert _name_from_email("asha.rao@example.com") == "Asha Rao"
    assert _name_from_email("dev_test-1+tag@x.io") == "Dev Test 1 Tag"
    assert _name_from_email("@x.io") == "FinPilot User"


def test_signing_in_again_needs_the_same_password(client):
    email = new_email()
    assert login(client, email, "first-password").status_code == 200

    assert login(TestClient(app), email, "first-password").status_code == 200
    wrong = login(TestClient(app), email, "something else")
    assert wrong.status_code == 401
    assert "Incorrect password for this email" in wrong.json()["detail"]


def test_first_sign_in_for_one_email_creates_exactly_one_account(db_session):
    from concurrent.futures import ThreadPoolExecutor

    email = new_email()
    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(lambda _: login(TestClient(app), email, "same-pass").status_code, range(4)))
    assert codes == [200, 200, 200, 200]
    assert db_session.query(User).filter(User.email == email).count() == 1


def test_a_google_only_account_cannot_sign_in_with_a_password(client, db_session):
    email = new_email()
    db_session.add(User(google_sub=f"google-{uuid.uuid4().hex}", email=email, name="G"))
    db_session.commit()
    assert login(client, email, "anything").status_code == 401


def test_login_validation(client):
    assert client.post("/api/auth/login", json={"email": "nope", "password": "x"}).status_code == 422
    assert client.post("/api/auth/login", json={"email": "a@b.co", "password": ""}).status_code == 422
    assert client.post("/api/auth/login", json={"email": "a@b.co"}).status_code == 422


def test_repeated_failures_lock_the_account_out_even_for_the_right_password(client):
    email = new_email()
    register(client, email)
    for _ in range(8):
        assert login(TestClient(app), email, "wrong").status_code == 401

    locked = login(TestClient(app), email, PASSWORD)
    assert locked.status_code == 429
    assert "Too many failed attempts" in locked.json()["detail"]

    login_throttle.reset()  # as if the window passed
    assert login(TestClient(app), email, PASSWORD).status_code == 200


def test_a_successful_login_clears_earlier_failures(client):
    email = new_email()
    register(client, email)
    for _ in range(5):
        login(TestClient(app), email, "wrong")
    assert login(TestClient(app), email, PASSWORD).status_code == 200
    for _ in range(5):
        assert login(TestClient(app), email, "wrong").status_code == 401  # counter restarted, not at 10


def test_lockout_is_per_account(client):
    victim, other = new_email(), new_email()
    register(client, victim)
    register(TestClient(app), other)
    for _ in range(8):
        login(TestClient(app), victim, "wrong")
    assert login(TestClient(app), victim, PASSWORD).status_code == 429
    assert login(TestClient(app), other, PASSWORD).status_code == 200


# --- the session behaves like a Google session ------------------------------------


def test_sessions_are_isolated_between_email_users(client):
    a, b = new_email(), new_email()
    register(client, a, name="Alice")
    client_b = TestClient(app)
    register(client_b, b, name="Bob")

    assert client.get("/api/auth/me").json()["name"] == "Alice"
    assert client_b.get("/api/auth/me").json()["name"] == "Bob"


def test_logout_ends_the_session_and_invalidates_the_old_cookie(client):
    register(client)
    old_access = client.cookies.get("fp_access")
    assert client.get("/api/auth/me").status_code == 200

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    replay = TestClient(app)
    replay.cookies.set("fp_access", old_access)
    assert replay.get("/api/auth/me").status_code == 401  # a copied cookie is dead too


def test_the_session_can_use_the_rest_of_the_app(client):
    register(client)
    assert client.get("/transactions").status_code == 200
    assert client.get("/categories").status_code == 200
    assert client.get("/api/onboarding/profile").status_code == 200
    created = client.post("/transactions", json={"date": "2026-10-01", "description": "First entry", "amount_minor": -5000})
    assert created.status_code == 201


def test_google_sign_in_still_reports_the_google_provider(auth_client):
    assert auth_client.get("/api/auth/me").json()["auth_provider"] == "google"


def test_demo_guests_report_the_demo_provider(client):
    assert client.post("/api/demo/try").json()["auth_provider"] == "demo"


def test_email_cookies_are_cross_site_ready_in_production(client, monkeypatch):
    monkeypatch.setattr(security.settings, "app_env", "production")
    res = register(client)
    cookies = [v for k, v in res.headers.multi_items() if k == "set-cookie"]
    assert len(cookies) == 2
    for c in cookies:
        assert "SameSite=none" in c and "Secure" in c and "HttpOnly" in c


def test_failures_never_log_the_email_or_password(client, caplog):
    import logging

    caplog.set_level(logging.INFO)
    email = new_email()
    register(client, email, password="log-me-never-123")
    for _ in range(9):
        login(TestClient(app), email, "log-me-never-123x")
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert email not in logged and "log-me-never-123" not in logged


def test_hash_helpers_never_raise_on_garbage():
    assert verify_password(None, "x") is False
    assert verify_password("not-a-hash", "x") is False
    assert verify_password(hash_password("abc123"), "abc123") is True
