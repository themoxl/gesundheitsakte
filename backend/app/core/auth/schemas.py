from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.core.auth.service import MIN_PASSWORD_LENGTH
from app.schemas import ApiModel

Role = Literal["admin", "member"]
AccessLevel = Literal["read", "write"]
USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$")
SCOPE_RE = re.compile(r"^(\*|[a-z][a-z0-9_.:-]{0,40})$")


def _check_username(value: str) -> str:
    value = value.strip()
    if not USERNAME_RE.match(value):
        raise ValueError("username: 2-64 characters, letters, digits, . _ -")
    return value


def _check_password(value: str) -> str:
    if len(value) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must have at least {MIN_PASSWORD_LENGTH} characters")
    return value


class AuthStatus(ApiModel):
    needs_setup: bool
    authenticated: bool


class SetupRequest(ApiModel):
    username: str
    password: str
    display_name: str = ""

    _u = field_validator("username")(_check_username)
    _p = field_validator("password")(_check_password)


class LoginRequest(ApiModel):
    username: str
    password: str


class PersonAccessItem(ApiModel):
    person_id: str
    level: AccessLevel = "read"


class UserRead(ApiModel):
    id: str
    username: str
    display_name: str
    role: Role
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None
    person_access: list[PersonAccessItem] = Field(default_factory=list)


class MeRead(UserRead):
    pass


class UserCreate(ApiModel):
    username: str
    password: str
    display_name: str = ""
    role: Role = "member"
    person_access: list[PersonAccessItem] = Field(default_factory=list)

    _u = field_validator("username")(_check_username)
    _p = field_validator("password")(_check_password)


class UserUpdate(ApiModel):
    display_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = None

    @field_validator("password")
    @classmethod
    def _pw(cls, value: str | None) -> str | None:
        return None if value is None else _check_password(value)


class PasswordChange(ApiModel):
    current_password: str
    new_password: str

    _p = field_validator("new_password")(_check_password)


class ApiTokenCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["ingest"], min_length=1)
    person_id: str | None = None

    @field_validator("scopes")
    @classmethod
    def _scopes(cls, value: list[str]) -> list[str]:
        for scope in value:
            if not SCOPE_RE.match(scope):
                raise ValueError(f"invalid scope {scope!r}")
        return value


class ApiTokenRead(ApiModel):
    id: str
    name: str
    token_prefix: str
    scopes: list[str]
    person_id: str | None
    created_by: str | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiTokenCreated(ApiTokenRead):
    token: str  # shown exactly once
