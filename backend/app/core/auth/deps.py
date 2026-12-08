"""Authentication and authorisation dependencies - use these in every module.

=========================================  ============================================================
``CurrentUser``                            logged-in user (session cookie) or 401 ``not_authenticated``
``AdminUser``                              admin or 403 ``admin_required``
``ReadablePerson`` / ``WritablePerson``    :class:`Person` from path/query ``person_id`` with access check
``require_person_access(session, user,     imperative check (for ``person_id`` in a JSON body); returns
person_id, write=False)``                  the Person, raises 404 / 403 ``person_access_denied``
``accessible_person_ids(session, user)``   ``None`` for admins (= all), else the granted ids
``token_auth("ingest")``                   dependency factory: Bearer API token with scope, else 401/403
=========================================  ============================================================
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import service
from app.core.auth.cookies import session_cookie_name
from app.core.auth.models import ApiToken, PersonAccess, User
from app.core.persons.models import Person
from app.db import SessionDep, utcnow
from app.errors import ApiError, forbidden, not_found


def current_user_optional(request: Request, session: SessionDep) -> User | None:
    cached = getattr(request.state, "user", None)
    if cached is not None:
        return cached
    raw = request.cookies.get(session_cookie_name(request))
    if not raw:
        return None
    settings = request.app.state.settings
    user = service.user_from_cookie(session, raw, request.app.state.secret, settings.session_days)
    request.state.user = user
    return user


def current_user(user: Annotated[User | None, Depends(current_user_optional)]) -> User:
    if user is None or not user.is_active:
        raise ApiError(401, "not_authenticated", "Login required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
OptionalUser = Annotated[User | None, Depends(current_user_optional)]


def require_admin(user: CurrentUser) -> User:
    if not user.is_admin:
        raise forbidden("Admin role required", code="admin_required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


def accessible_person_ids(session: Session, user: User, *, write: bool = False) -> set[str] | None:
    """``None`` = every person (admin). Otherwise the ids the member may read (or write)."""
    if user.is_admin:
        return None
    query = select(PersonAccess.person_id).where(PersonAccess.user_id == user.id)
    if write:
        query = query.where(PersonAccess.level == "write")
    return set(session.scalars(query))


def can_access_person(session: Session, user: User, person_id: str, *, write: bool = False) -> bool:
    if user.is_admin:
        return True
    ids = accessible_person_ids(session, user, write=write)
    return ids is not None and person_id in ids


def require_person_access(session: Session, user: User, person_id: str, *, write: bool = False) -> Person:
    """Return the person or raise 404 ``not_found`` / 403 ``person_access_denied``."""
    person = session.get(Person, person_id)
    if person is None:
        raise not_found("person")
    if not can_access_person(session, user, person_id, write=write):
        raise forbidden("No access to this person" + (" (write)" if write else ""), code="person_access_denied")
    return person


def _person_reader(person_id: str, user: CurrentUser, session: SessionDep) -> Person:
    return require_person_access(session, user, person_id)


def _person_writer(person_id: str, user: CurrentUser, session: SessionDep) -> Person:
    return require_person_access(session, user, person_id, write=True)


ReadablePerson = Annotated[Person, Depends(_person_reader)]
WritablePerson = Annotated[Person, Depends(_person_writer)]


def require_token_owner(session: Session, token: ApiToken) -> User:
    user = session.get(User, token.created_by) if token.created_by is not None else None
    if user is None or not user.is_active:
        raise forbidden("Token creator is no longer active", code="token_owner_inactive")
    return user


def token_auth(scope: str) -> Callable[..., ApiToken]:
    """Dependency factory for integrations: ``token: Annotated[ApiToken, Depends(token_auth("ingest"))]``.

    Accepts ``Authorization: Bearer ga_...``. The token must be active and carry ``scope`` (or ``*``).
    ``token.person_id`` (if set) restricts the token to that person - endpoints must enforce it.
    """

    def dependency(request: Request, session: SessionDep) -> ApiToken:
        scheme, _, raw = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not raw.strip():
            raise ApiError(401, "token_required", "Bearer token required")
        token = service.verify_api_token(session, raw.strip())
        if token is None:
            raise ApiError(401, "invalid_token", "Invalid or revoked token")
        if scope not in token.scopes and "*" not in token.scopes:
            raise ApiError(403, "insufficient_scope", f"Token lacks scope {scope!r}")
        token.last_used_at = utcnow()
        session.commit()
        return token

    dependency.__name__ = f"token_auth_{scope}"
    return dependency
