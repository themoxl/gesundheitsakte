"""Passwords (argon2), login sessions (signed cookie + server-side row) and API tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.auth.models import ApiToken, AuthSession, PersonAccess, User
from app.db import utcnow

SESSION_COOKIE = "ga_session"
# Plain-HTTP twin with GA_SECURE_COOKIES=auto (see app.core.auth.cookies).
SESSION_COOKIE_HTTP = "ga_session_http"
SESSION_COOKIES = (SESSION_COOKIE, SESSION_COOKIE_HTTP)
TOKEN_PREFIX = "ga_"  # noqa: S105 - prefix, not a secret
MIN_PASSWORD_LENGTH = 8

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _sign(secret: bytes, token: str) -> str:
    digest = hmac.new(secret, token.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def user_count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(User)) or 0


def get_user_by_username(session: Session, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == username.strip().lower()))


def create_user(session: Session, username: str, password: str, role: str = "member", display_name: str = "") -> User:
    user = User(
        username=username.strip().lower(),
        display_name=display_name or username.strip(),
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    session.flush()
    return user


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = get_user_by_username(session, username)
    if user is None:
        _hasher.hash(password)  # equalise timing for unknown users
        return None
    if not user.is_active or not verify_password(user.password_hash, password):
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


# --- sessions ----------------------------------------------------------------------------------
def create_login_session(session: Session, user: User, secret: bytes, days: int, user_agent: str | None = None) -> str:
    """Create a session row and return the cookie value ``<token>.<hmac>``."""
    token = secrets.token_urlsafe(32)
    now = utcnow()
    session.add(
        AuthSession(
            token_hash=sha256_hex(token),
            user_id=user.id,
            expires_at=now + timedelta(days=days),
            last_seen_at=now,
            user_agent=(user_agent or "")[:200] or None,
        )
    )
    user.last_login_at = now
    return f"{token}.{_sign(secret, token)}"


def _token_from_cookie(cookie_value: str, secret: bytes) -> str | None:
    token, _, signature = cookie_value.rpartition(".")
    if not token or not signature:
        return None
    if not hmac.compare_digest(signature, _sign(secret, token)):
        return None
    return token


def user_from_cookie(session: Session, cookie_value: str, secret: bytes, days: int) -> User | None:
    token = _token_from_cookie(cookie_value, secret)
    if token is None:
        return None
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == sha256_hex(token)))
    if row is None:
        return None
    now = utcnow()
    if row.expires_at <= now:
        session.delete(row)
        session.commit()
        return None
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if now - row.last_seen_at > timedelta(hours=1):  # sliding expiry, at most one write per hour
        row.last_seen_at = now
        row.expires_at = now + timedelta(days=days)
        session.commit()
    return user


def delete_login_session(session: Session, cookie_value: str, secret: bytes) -> None:
    token = _token_from_cookie(cookie_value, secret)
    if token is None:
        return
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == sha256_hex(token)))
    if row is not None:
        session.delete(row)


def delete_user_sessions(session: Session, user_id: str) -> None:
    for row in session.scalars(select(AuthSession).where(AuthSession.user_id == user_id)):
        session.delete(row)


# --- API tokens --------------------------------------------------------------------------------
def create_api_token(
    session: Session, name: str, scopes: list[str], person_id: str | None, created_by: str | None
) -> tuple[ApiToken, str]:
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    token = ApiToken(
        name=name,
        token_hash=sha256_hex(raw),
        token_prefix=raw[:10],
        scopes=sorted(set(scopes)),
        person_id=person_id,
        created_by=created_by,
    )
    session.add(token)
    session.flush()
    return token, raw


def verify_api_token(session: Session, raw: str) -> ApiToken | None:
    if not raw.startswith(TOKEN_PREFIX):
        return None
    token = session.scalar(select(ApiToken).where(ApiToken.token_hash == sha256_hex(raw)))
    if token is None or token.revoked_at is not None:
        return None
    return token


def revoke_user_tokens(session: Session, user_id: str) -> None:
    session.execute(
        update(ApiToken)
        .where(ApiToken.created_by == user_id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


# --- access ------------------------------------------------------------------------------------
def access_levels(session: Session, user: User) -> dict[str, str]:
    """``{person_id: "read"|"write"}`` for a member (admins: empty, they access everyone)."""
    rows = session.scalars(select(PersonAccess).where(PersonAccess.user_id == user.id))
    return {row.person_id: row.level for row in rows}


class LoginThrottle:
    """In-memory brake against password guessing: 5 failures per key -> 60 s lock (per process)."""

    def __init__(self, max_failures: int = 5, lock_seconds: float = 60.0) -> None:
        self.max_failures = max_failures
        self.lock_seconds = lock_seconds
        self._failures: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def locked(self, key: str) -> bool:
        with self._lock:
            count, since = self._failures.get(key, (0, 0.0))
            if count >= self.max_failures and time.monotonic() - since < self.lock_seconds:
                return True
            if count >= self.max_failures:
                self._failures.pop(key, None)
            return False

    def failure(self, key: str) -> None:
        with self._lock:
            count, _ = self._failures.get(key, (0, 0.0))
            self._failures[key] = (count + 1, time.monotonic())

    def success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_throttle = LoginThrottle()


# --- one-time login links ----------------------------------------------------------------------
LOGIN_TICKET_SECONDS = 60


class LoginTickets:
    """Single-use login links that a trusted integration hands to the browser (e.g. a Home Assistant panel).

    Kept in memory - the server is one process (``app serve``); a restart only voids unredeemed links.
    Only the SHA-256 of a ticket is stored; it works once and expires after ``ttl`` seconds.
    """

    def __init__(self, ttl: float = LOGIN_TICKET_SECONDS, max_open: int = 256) -> None:
        self.ttl = ttl
        self.max_open = max_open
        self._open: dict[str, tuple[str, str | None, float]] = {}
        self._lock = threading.Lock()

    def issue(self, user_id: str, token_id: str | None = None) -> str:
        ticket = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            for key in [key for key, (_, _, expires) in self._open.items() if expires <= now]:
                del self._open[key]
            if len(self._open) >= self.max_open:
                del self._open[min(self._open, key=lambda key: self._open[key][2])]
            self._open[sha256_hex(ticket)] = (user_id, token_id, now + self.ttl)
        return ticket

    def redeem(self, ticket: str) -> tuple[str, str | None] | None:
        """``(user_id, token_id)`` once per ticket, ``None`` for unknown, used or expired tickets."""
        with self._lock:
            entry = self._open.pop(sha256_hex(ticket), None)
        if entry is None or entry[2] <= time.monotonic():
            return None
        return entry[0], entry[1]


login_tickets = LoginTickets()


def issue_login_ticket(user: User, token: ApiToken | None = None) -> str:
    """Path of a one-time link that logs ``user`` in (``token``: must still be active when redeemed).

    Only for integrations that have already authorised this explicitly (see Home Assistant ``ha.login``).
    """
    ticket = login_tickets.issue(user.id, token.id if token is not None else None)
    return f"/api/v1/auth/ticket?ticket={ticket}"


def user_for_ticket(session: Session, ticket: str) -> User | None:
    redeemed = login_tickets.redeem(ticket)
    if redeemed is None:
        return None
    user_id, token_id = redeemed
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        return None
    if token_id is not None:
        token = session.get(ApiToken, token_id)
        if token is None or token.revoked_at is not None:
            return None
    return user
