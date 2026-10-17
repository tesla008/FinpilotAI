"""Password hashing and brute-force throttling for email sign-in.

Passwords are hashed with Argon2id (argon2-cffi's defaults); the plain text is
never stored, logged, or returned. Verification always does a full hash
comparison — even for an unknown email — so response time doesn't reveal
whether an account exists.
"""
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128  # bounds hashing cost; nobody needs a longer password

_hasher = PasswordHasher()
# A real hash of a throwaway value, verified against when the email is unknown
# or has no password, so "no such account" costs the same as "wrong password".
_DUMMY_HASH = _hasher.hash("not-a-real-password-just-equalising-timing")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """True only for a correct password. Never raises on a bad/missing hash."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


class LoginThrottle:
    """Locks an email out for a while after repeated failed sign-ins, whatever
    IP the attempts come from (behind a shared proxy the IP isn't a reliable
    key). In-memory and per-process: enough to stop online guessing against one
    server; a multi-instance deploy would move this into Redis or the DB."""

    def __init__(self, max_failures: int = 8, window_seconds: int = 600):
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        recent = [t for t in self._failures.get(key, []) if t > now - self.window_seconds]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def is_locked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key, time.monotonic())) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._recent(key, now)
            self._failures.setdefault(key, []).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_throttle = LoginThrottle()
