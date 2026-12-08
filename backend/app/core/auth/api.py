from __future__ import annotations

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import service
from app.core.auth.cookies import secure_cookie, session_cookie_name
from app.core.auth.deps import AdminUser, CurrentUser, OptionalUser, can_access_person
from app.core.auth.models import ApiToken, PersonAccess, User
from app.core.auth.schemas import (
    ApiTokenCreate,
    ApiTokenCreated,
    ApiTokenRead,
    AuthStatus,
    LoginRequest,
    MeRead,
    PasswordChange,
    PersonAccessItem,
    SetupRequest,
    UserCreate,
    UserRead,
    UserUpdate,
)
from app.core.persons.models import Person
from app.db import SessionDep, utcnow
from app.errors import ApiError, bad_request, conflict, forbidden, not_found
from app.schemas import Page

router = APIRouter()


def _user_read(session: Session, user: User) -> UserRead:
    levels = service.access_levels(session, user)
    data = UserRead.model_validate(user)
    data.person_access = [PersonAccessItem(person_id=pid, level=lvl) for pid, lvl in sorted(levels.items())]  # type: ignore[arg-type]
    return data


def _set_cookie(request: Request, response: Response, value: str) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        session_cookie_name(request),
        value,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="strict",
        secure=secure_cookie(request),
        path="/",
    )


def _start_session(request: Request, response: Response, session: Session, user: User) -> None:
    settings = request.app.state.settings
    cookie = service.create_login_session(
        session, user, request.app.state.secret, settings.session_days, request.headers.get("user-agent")
    )
    session.commit()
    _set_cookie(request, response, cookie)


@router.get("/status", response_model=AuthStatus)
def auth_status(session: SessionDep, user: OptionalUser) -> AuthStatus:
    return AuthStatus(needs_setup=service.user_count(session) == 0, authenticated=user is not None)


@router.post("/setup", response_model=MeRead, status_code=status.HTTP_201_CREATED)
def setup(body: SetupRequest, request: Request, response: Response, session: SessionDep) -> UserRead:
    """First run only: create the first (admin) account and log in."""
    if service.user_count(session) > 0:
        raise conflict("setup_done", "Setup already completed")
    user = service.create_user(session, body.username, body.password, role="admin", display_name=body.display_name)
    _start_session(request, response, session, user)
    return _user_read(session, user)


@router.post("/login", response_model=MeRead)
def login(body: LoginRequest, request: Request, response: Response, session: SessionDep) -> UserRead:
    client = request.client.host if request.client else "?"
    key = f"{body.username.strip().lower()}|{client}"
    if service.login_throttle.locked(key):
        raise ApiError(429, "too_many_attempts", "Too many failed logins, wait a minute")
    user = service.authenticate(session, body.username, body.password)
    if user is None:
        service.login_throttle.failure(key)
        raise ApiError(401, "invalid_credentials", "Wrong username or password")
    service.login_throttle.success(key)
    _start_session(request, response, session, user)
    return _user_read(session, user)


def _local_path(value: str) -> str:
    """Only paths on this server - never another host (``//host``, ``/\\host``) or control characters."""
    if not value.startswith("/") or value.startswith("//") or "\\" in value or any(ord(c) < 33 for c in value):
        return "/"
    return value[:2048]


@router.get("/ticket", include_in_schema=False)
def redeem_login_ticket(
    request: Request, session: SessionDep, current: OptionalUser, ticket: str = "", next: str = "/"
) -> Response:
    """One-time login link from a trusted integration (``service.issue_login_ticket``), then the app.

    Invalid, used or expired links just lead to the normal login page. An existing session of the same
    user is kept, so opening the Home Assistant panel again does not pile up sessions.
    """
    client = request.client.host if request.client else "?"
    key = f"ticket|{client}"
    user = None
    if ticket and not service.login_throttle.locked(key):
        user = service.user_for_ticket(session, ticket)
        if user is None:
            service.login_throttle.failure(key)
    if user is None:
        return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    response = RedirectResponse(_local_path(next), status_code=status.HTTP_303_SEE_OTHER)
    if current is None or current.id != user.id:
        old = request.cookies.get(session_cookie_name(request))
        if old:
            service.delete_login_session(session, old, request.app.state.secret)
        _start_session(request, response, session, user)
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, session: SessionDep) -> Response:
    name = session_cookie_name(request)
    raw = request.cookies.get(name)
    if raw:
        service.delete_login_session(session, raw, request.app.state.secret)
        session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(name, path="/", httponly=True, samesite="strict")
    return response


@router.get("/me", response_model=MeRead)
def me(user: CurrentUser, session: SessionDep) -> UserRead:
    return _user_read(session, user)


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordChange, user: CurrentUser, session: SessionDep) -> None:
    if not service.verify_password(user.password_hash, body.current_password):
        raise bad_request("invalid_credentials", "Current password is wrong")
    user.password_hash = service.hash_password(body.new_password)
    session.commit()


# --- user administration (admins) ------------------------------------------------------------
def _get_user(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise not_found("user")
    return user


def _replace_access(session: Session, user: User, items: list[PersonAccessItem]) -> None:
    for row in session.scalars(select(PersonAccess).where(PersonAccess.user_id == user.id)):
        session.delete(row)
    session.flush()
    levels = {item.person_id: item.level for item in items}  # last entry per person wins
    for person_id, level in levels.items():
        if session.get(Person, person_id) is None:
            raise bad_request("unknown_person", "Unknown person in access list")
        session.add(PersonAccess(user_id=user.id, person_id=person_id, level=level))


def _admin_count(session: Session) -> int:
    query = select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
    return session.scalar(query) or 0


@router.get("/users", response_model=Page[UserRead])
def list_users(_admin: AdminUser, session: SessionDep) -> Page[UserRead]:
    users = list(session.scalars(select(User).order_by(User.username)))
    return Page(items=[_user_read(session, u) for u in users], total=len(users))


@router.post("/users", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, _admin: AdminUser, session: SessionDep) -> UserRead:
    if service.get_user_by_username(session, body.username) is not None:
        raise conflict("username_taken", "Username already exists")
    user = service.create_user(session, body.username, body.password, role=body.role, display_name=body.display_name)
    _replace_access(session, user, body.person_access)
    session.commit()
    return _user_read(session, user)


@router.get("/users/{user_id}", response_model=UserRead)
def get_user(user_id: str, _admin: AdminUser, session: SessionDep) -> UserRead:
    return _user_read(session, _get_user(session, user_id))


@router.patch("/users/{user_id}", response_model=UserRead)
def update_user(user_id: str, body: UserUpdate, admin: AdminUser, session: SessionDep) -> UserRead:
    user = _get_user(session, user_id)
    demoting = (body.role == "member" or body.is_active is False) and user.is_admin
    if demoting and _admin_count(session) <= 1:
        raise conflict("last_admin", "The last admin cannot be demoted or deactivated")
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            service.delete_user_sessions(session, user.id)
            service.revoke_user_tokens(session, user.id)
    if body.password is not None:
        user.password_hash = service.hash_password(body.password)
        if user.id != admin.id:
            service.delete_user_sessions(session, user.id)
    session.commit()
    return _user_read(session, user)


@router.put("/users/{user_id}/access", response_model=UserRead)
def set_user_access(user_id: str, body: list[PersonAccessItem], _admin: AdminUser, session: SessionDep) -> UserRead:
    user = _get_user(session, user_id)
    _replace_access(session, user, body)
    session.commit()
    return _user_read(session, user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: str, admin: AdminUser, session: SessionDep) -> None:
    user = _get_user(session, user_id)
    if user.id == admin.id:
        raise conflict("cannot_delete_self", "You cannot delete your own account")
    if user.is_admin and _admin_count(session) <= 1:
        raise conflict("last_admin", "The last admin cannot be deleted")
    service.revoke_user_tokens(session, user.id)
    session.delete(user)
    session.commit()


# --- API tokens ------------------------------------------------------------------------------
@router.get("/tokens", response_model=Page[ApiTokenRead])
def list_tokens(user: CurrentUser, session: SessionDep) -> Page[ApiTokenRead]:
    query = select(ApiToken).order_by(ApiToken.created_at.desc())
    if not user.is_admin:
        query = query.where(ApiToken.created_by == user.id)
    tokens = list(session.scalars(query))
    return Page(items=[ApiTokenRead.model_validate(t) for t in tokens], total=len(tokens))


@router.post("/tokens", response_model=ApiTokenCreated, status_code=status.HTTP_201_CREATED)
def create_token(body: ApiTokenCreate, user: CurrentUser, session: SessionDep) -> ApiTokenCreated:
    if body.person_id is None and not user.is_admin:
        raise forbidden("Members can only create tokens bound to a person", code="person_required")
    if body.person_id is not None:
        if session.get(Person, body.person_id) is None:
            raise not_found("person")
        if not can_access_person(session, user, body.person_id, write=True):
            raise forbidden("No write access to this person", code="person_access_denied")
    token, raw = service.create_api_token(session, body.name, body.scopes, body.person_id, user.id)
    session.commit()
    return ApiTokenCreated(**ApiTokenRead.model_validate(token).model_dump(by_alias=False), token=raw)


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token(token_id: str, user: CurrentUser, session: SessionDep) -> None:
    token = session.get(ApiToken, token_id)
    if token is None or (not user.is_admin and token.created_by != user.id):
        raise not_found("token")
    if token.revoked_at is None:
        token.revoked_at = utcnow()
        session.commit()
