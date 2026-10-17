from datetime import datetime

import re
import unicodedata

from pydantic import BaseModel, EmailStr, field_validator

from app.core.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH

MAX_NAME_LENGTH = 80


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    picture_url: str | None
    created_at: datetime
    onboarding_status: str
    # True for an anonymous "Try demo" guest account — there's no real
    # account behind it, so the frontend shouldn't offer a demo toggle.
    is_demo: bool
    # True when a real account currently has test mode switched on and is
    # viewing its shadow demo data instead of its own.
    test_mode_enabled: bool
    # How this account signs in: "google", "email", or "demo" (a guest).
    auth_provider: str = "google"

    model_config = {"from_attributes": True}


class GoogleSignInRequest(BaseModel):
    id_token: str


def _normalise_email(value: str) -> str:
    return value.strip().lower()


def _validate_password(value: str) -> str:
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    if len(value) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Use at most {MAX_PASSWORD_LENGTH} characters.")
    return value


class EmailRegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str

    @field_validator("name")
    @classmethod
    def name_clean(cls, v: str) -> str:
        kept = "".join(" " if ch in "\t\n\r" else ch for ch in unicodedata.normalize("NFC", v) if ch in "\t\n\r" or unicodedata.category(ch) != "Cc")
        cleaned = re.sub(r"\s+", " ", kept).strip()
        if not cleaned:
            raise ValueError("Enter your name.")
        if len(cleaned) > MAX_NAME_LENGTH:
            raise ValueError(f"Name can be at most {MAX_NAME_LENGTH} characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def email_lower(cls, v: str) -> str:
        return _normalise_email(v)

    @field_validator("password")
    @classmethod
    def password_ok(cls, v: str) -> str:
        return _validate_password(v)


class EmailLoginRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def email_lower(cls, v: str) -> str:
        return _normalise_email(v)

    @field_validator("password")
    @classmethod
    def password_present(cls, v: str) -> str:
        # Not the strength rule: an existing account must still be able to try
        # whatever its password is. Only an absurd length is refused (hashing cost).
        if not v:
            raise ValueError("Enter your password.")
        if len(v) > MAX_PASSWORD_LENGTH:
            raise ValueError("Incorrect email or password.")
        return v
