"""Makes sure session tokens are always signed with a real secret.

JWT_SECRET is meant to be set in the environment, but a deploy that forgets it
would otherwise sign every session with an empty key — anyone who knew a
user's id could then mint a valid session for them. Instead, when no
JWT_SECRET is configured, the server generates a strong random one on first
start and keeps it in its own database, so it's stable across restarts and
redeploys. An explicit JWT_SECRET always wins.
"""
import logging
import secrets

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.app_secret import AppSecret

logger = logging.getLogger("finpilot.secrets")

JWT_SECRET_NAME = "jwt_secret"


def ensure_jwt_secret(db: Session, settings: Settings) -> None:
    if settings.jwt_secret:
        return

    row = db.get(AppSecret, JWT_SECRET_NAME)
    if row is None:
        db.add(AppSecret(name=JWT_SECRET_NAME, value=secrets.token_hex(32)))
        try:
            db.commit()
            logger.warning("JWT_SECRET is not set; generated one and stored it in the database.")
        except IntegrityError:
            # Another worker generated it at the same moment — use theirs.
            db.rollback()
        row = db.get(AppSecret, JWT_SECRET_NAME)

    settings.jwt_secret = row.value
