import hashlib
import secrets
import time
from collections import defaultdict
from datetime import timedelta
from threading import Lock

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Role, User, UserSession, utcnow

COOKIE_NAME = "jobpilot_session"
MIN_PASSWORD_LENGTH = 12
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Always performs a hash check, so unknown emails take as long as wrong passwords."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


class LoginThrottle:
    """Per-process limit on failed logins. Move to a shared store if running multiple workers."""

    def __init__(self, limit: int = 5, window_seconds: int = 900):
        self.limit, self.window = limit, window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def blocked(self, key: str) -> bool:
        cutoff = time.monotonic() - self.window
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if t > cutoff]
            if recent:
                self._failures[key] = recent
            else:
                self._failures.pop(key, None)
            return len(recent) >= self.limit

    def fail(self, key: str) -> None:
        with self._lock:
            self._failures[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_throttle = LoginThrottle()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(delete(UserSession).where(UserSession.expires_at < utcnow()))
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id,
                       expires_at=utcnow() + timedelta(hours=settings.session_hours)))
    db.commit()
    return token


def end_session(db: Session, token: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
    db.commit()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    session = db.get(UserSession, _token_hash(token)) if token else None
    if not session or session.expires_at <= utcnow() or not session.user.is_active:
        raise HTTPException(401, "Not authenticated")
    return session.user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role is not Role.ADMIN:
        raise HTTPException(403, "Administrator access required")
    return user
