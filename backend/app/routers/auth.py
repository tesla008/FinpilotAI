import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.passwords import hash_password, login_throttle, needs_rehash, verify_password
from app.core.rate_limit import enforce_ip_rate_limit
from app.core.validation import user_write_lock
from app.core.security import (
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    create_access_token,
    get_current_user,
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
    set_auth_cookies,
    verify_google_id_token,
)
from app.models.base import new_uuid
from app.models.budget import Budget
from app.models.category import Category
from app.models.fino_message import FinoMessage
from app.models.forecast import Forecast
from app.models.goal import Goal
from app.models.recommendation import Recommendation
from app.models.refresh_token import RefreshToken
from app.models.transaction import Transaction
from app.models.user import User
from app.models.user_profile import UserProfile
from app.schemas.user import MAX_NAME_LENGTH, EmailLoginRequest, EmailRegisterRequest, GoogleSignInRequest, UserResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger("finpilot.auth")


def _to_user_response(db: Session, user: User) -> UserResponse:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    return UserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        picture_url=user.picture_url,
        created_at=user.created_at,
        onboarding_status=profile.status if profile else "not_started",
        is_demo=user.is_demo,
        test_mode_enabled=user.test_mode_enabled,
        auth_provider="demo" if user.is_demo else ("email" if user.password_hash else "google"),
    )


def _claim_orphaned_data(db: Session, user_id: str) -> None:
    """Assigns every currently-unscoped row to the first user account ever
    created. This app predates auth — this data was never in localStorage,
    it's already in the DB, just unscoped — so this is the real equivalent
    of "import my local data" for whoever signs in first."""
    db.query(Transaction).filter(Transaction.user_id.is_(None)).update({"user_id": user_id})
    db.query(Budget).filter(Budget.user_id.is_(None)).update({"user_id": user_id})
    db.query(Goal).filter(Goal.user_id.is_(None)).update({"user_id": user_id})
    db.query(Category).filter(Category.user_id.is_(None), Category.is_system.is_(False)).update({"user_id": user_id})


@router.post("/google", response_model=UserResponse)
def sign_in_with_google(payload: GoogleSignInRequest, response: Response, db: Session = Depends(get_db)):
    identity = verify_google_id_token(payload.id_token)

    user = db.query(User).filter(User.google_sub == identity.sub).first()
    if user is None:
        is_first_ever_user = db.query(User).count() == 0
        user = User(google_sub=identity.sub, email=identity.email, name=identity.name, picture_url=identity.picture)
        db.add(user)
        db.flush()  # assigns user.id without committing yet
        if is_first_ever_user:
            _claim_orphaned_data(db, user.id)
    else:
        user.email = identity.email
        user.name = identity.name
        user.picture_url = identity.picture

    access_token = create_access_token(user)
    refresh_token = issue_refresh_token(db, user)
    db.commit()
    db.refresh(user)

    set_auth_cookies(response, access_token, refresh_token)
    return _to_user_response(db, user)


_BAD_CREDENTIALS = "Incorrect password for this email. Use the password you first signed in with, or sign in with a different email."


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_with_email(
    payload: EmailRegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)
):
    """Creates an email + password account and signs it in with the same
    session cookies Google sign-in issues, so onboarding and everything after
    it behave identically."""
    enforce_ip_rate_limit(request, "email-register", max_per_minute=20)

    # The check and the insert happen under one lock so two simultaneous sign-ups
    # for the same address can't both pass. Demo shadow accounts copy a real
    # user's email, so they're excluded from the "already taken" check.
    with user_write_lock(f"register:{payload.email}"):
        existing = db.query(User).filter(User.email == payload.email, User.is_demo.is_(False)).first()
        if existing is not None:
            detail = (
                "This email is already registered with Google — use Continue with Google."
                if not existing.password_hash
                else "An account with this email already exists. Try signing in instead."
            )
            raise HTTPException(status.HTTP_409_CONFLICT, detail)

        user = User(
            google_sub=f"email-{new_uuid()}",
            email=payload.email,
            name=payload.name,
            picture_url=None,
            password_hash=hash_password(payload.password),
        )
        try:
            db.add(user)
            db.flush()
            access_token = create_access_token(user)
            refresh_token = issue_refresh_token(db, user)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Email sign-up failed: %s", type(exc).__name__)
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "Couldn't create your account. Please try again."
            ) from exc
    db.refresh(user)

    set_auth_cookies(response, access_token, refresh_token)
    return _to_user_response(db, user)


def _name_from_email(email: str) -> str:
    """'asha.rao@example.com' -> 'Asha Rao', for accounts created at sign-in."""
    local = re.sub(r"[._\-+]+", " ", email.split("@", 1)[0]).strip()
    return (local.title() or "FinPilot User")[:MAX_NAME_LENGTH]


def _create_email_account(db: Session, email: str, password: str) -> User:
    user = User(
        google_sub=f"email-{new_uuid()}",
        email=email,
        name=_name_from_email(email),
        picture_url=None,
        password_hash=hash_password(password),
    )
    db.add(user)
    db.flush()
    return user


@router.post("/login", response_model=UserResponse)
def login_with_email(payload: EmailLoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Signs in with email + password. An email with no account yet gets one
    on the spot, with the password that was typed — there's no separate
    sign-up step. An email that already has an account still needs its own
    password."""
    enforce_ip_rate_limit(request, "email-login", max_per_minute=60)

    if login_throttle.is_locked(payload.email):
        logger.warning("Email sign-in throttled after repeated failures")
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Please wait a few minutes and try again."
        )

    # The lookup and a possible insert happen under one lock, so two
    # simultaneous first sign-ins for the same email create one account.
    with user_write_lock(f"register:{payload.email}"):
        existing = (
            db.query(User)
            .filter(User.email == payload.email, User.is_demo.is_(False))
            .order_by(User.created_at)
            .all()
        )
        user = next((u for u in existing if u.password_hash), None)

        if user is None and not existing:
            try:
                user = _create_email_account(db, payload.email, payload.password)
            except SQLAlchemyError as exc:
                db.rollback()
                logger.error("Email sign-up at sign-in failed: %s", type(exc).__name__)
                raise HTTPException(
                    status.HTTP_500_INTERNAL_SERVER_ERROR, "Couldn't create your account. Please try again."
                ) from exc
        else:
            # A Google-only account (no password) or a wrong password: same answer.
            if not verify_password(user.password_hash if user else None, payload.password) or user is None:
                login_throttle.record_failure(payload.email)
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, _BAD_CREDENTIALS)
            login_throttle.clear(payload.email)
            if needs_rehash(user.password_hash):
                user.password_hash = hash_password(payload.password)

        access_token = create_access_token(user)
        refresh_token = issue_refresh_token(db, user)
        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Email sign-in failed: %s", type(exc).__name__)
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Couldn't sign you in. Please try again.") from exc
    db.refresh(user)

    set_auth_cookies(response, access_token, refresh_token)
    return _to_user_response(db, user)


@router.post("/refresh", response_model=UserResponse)
def refresh_session(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE_NAME)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No refresh session.")

    result = rotate_refresh_token(db, token)
    if result is None:
        clear_auth_cookies(response)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired — please sign in again.")

    user, access_token, refresh_token = result
    set_auth_cookies(response, access_token, refresh_token)
    return _to_user_response(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = request.cookies.get(REFRESH_COOKIE_NAME)
    if token:
        revoke_refresh_token(db, token)

    # Belt-and-suspenders: bump token_version so the user is fully signed
    # out (including other sessions' access tokens) even without the cookie.
    current_user.token_version += 1
    db.commit()

    clear_auth_cookies(response)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _to_user_response(db, current_user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Permanently deletes the account and every row it owns. User-owned
    categories only — system categories (user_id IS NULL) are shared and
    stay put for everyone else. If this account has a linked shadow demo
    account (from ever enabling test mode), that gets wiped too — nothing
    should survive a delete just because it lived in the demo namespace."""

    def _delete_all_owned_rows(uid: str) -> None:
        db.query(Transaction).filter(Transaction.user_id == uid).delete()
        db.query(Budget).filter(Budget.user_id == uid).delete()
        db.query(Goal).filter(Goal.user_id == uid).delete()
        db.query(Forecast).filter(Forecast.user_id == uid).delete()
        db.query(Recommendation).filter(Recommendation.user_id == uid).delete()
        db.query(Category).filter(Category.user_id == uid).delete()
        db.query(RefreshToken).filter(RefreshToken.user_id == uid).delete()
        db.query(UserProfile).filter(UserProfile.user_id == uid).delete()
        db.query(FinoMessage).filter(FinoMessage.user_id == uid).delete()

    if current_user.demo_shadow_user_id:
        shadow_id = current_user.demo_shadow_user_id
        _delete_all_owned_rows(shadow_id)
        db.query(User).filter(User.id == shadow_id).delete()

    _delete_all_owned_rows(current_user.id)
    db.delete(current_user)
    db.commit()

    clear_auth_cookies(response)
