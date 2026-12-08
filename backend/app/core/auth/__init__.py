"""Auth core: accounts, sessions, access grants, API tokens.

Modules import their dependencies from here::

    from app.core.auth import CurrentUser, ReadablePerson, WritablePerson, require_person_access
"""

from app.core.auth.deps import (
    AdminUser,
    CurrentUser,
    OptionalUser,
    ReadablePerson,
    WritablePerson,
    accessible_person_ids,
    can_access_person,
    current_user,
    require_admin,
    require_person_access,
    token_auth,
)
from app.core.auth.models import ApiToken, PersonAccess, User
from app.core.auth.service import LOGIN_TICKET_SECONDS, issue_login_ticket

__all__ = [
    "LOGIN_TICKET_SECONDS",
    "AdminUser",
    "ApiToken",
    "CurrentUser",
    "OptionalUser",
    "PersonAccess",
    "ReadablePerson",
    "User",
    "WritablePerson",
    "accessible_person_ids",
    "can_access_person",
    "current_user",
    "issue_login_ticket",
    "require_admin",
    "require_person_access",
    "token_auth",
]
