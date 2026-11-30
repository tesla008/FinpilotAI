"""Sessions are never signed with an empty key, even when JWT_SECRET is unset."""
from app.core.app_secrets import JWT_SECRET_NAME, ensure_jwt_secret
from app.core.config import Settings
from app.models.app_secret import AppSecret


import pytest


@pytest.fixture(autouse=True)
def _no_stored_secret(db_session):
    # The test database is shared across tests; start each one without a stored secret.
    db_session.query(AppSecret).delete()
    db_session.commit()


def test_generates_a_strong_secret_and_stores_it(db_session):
    settings = Settings(jwt_secret="")
    ensure_jwt_secret(db_session, settings)

    assert len(settings.jwt_secret) == 64
    assert db_session.get(AppSecret, JWT_SECRET_NAME).value == settings.jwt_secret


def test_reuses_the_stored_secret_across_restarts(db_session):
    first = Settings(jwt_secret="")
    ensure_jwt_secret(db_session, first)
    second = Settings(jwt_secret="")
    ensure_jwt_secret(db_session, second)

    assert second.jwt_secret == first.jwt_secret


def test_an_explicit_jwt_secret_always_wins(db_session):
    settings = Settings(jwt_secret="configured-secret")
    ensure_jwt_secret(db_session, settings)

    assert settings.jwt_secret == "configured-secret"
    assert db_session.get(AppSecret, JWT_SECRET_NAME) is None
