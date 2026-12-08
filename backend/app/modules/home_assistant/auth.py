"""Least-privilege authorization for the native Home Assistant integration."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.auth import can_access_person, require_person_access
from app.core.auth.models import ApiToken, User
from app.core.persons.models import Person
from app.errors import ApiError, forbidden

HA_SCOPES = frozenset(
    {
        "ha.read",
        "ha.vitals",
        "ha.labs",
        "ha.reminders",
        "ha.records",
        "ha.journal",
        "ha.ai",
        "ha.reminders.write",
        "ha.journal.write",
        "ha.ingest",
        # Opens the whole app in the HA sidebar, logged in as the token's creator (one-time links).
        "ha.login",
    }
)
WRITE_SCOPES = frozenset({"ha.reminders.write", "ha.journal.write", "ha.ingest"})


@dataclass(frozen=True)
class HaAccess:
    person: Person
    user: User
    capabilities: tuple[str, ...]


def require_ha_access(session: Session, token: ApiToken, *scopes: str, write: bool = False) -> HaAccess:
    """Authorize against the explicit token scope and its creator's *current* permissions.

    A generic `*` token is not enough. Home Assistant credentials can never
    be unbound or select another person via a request parameter. Revoke a
    creator's access and their existing native integration tokens stop working.
    """
    if not token.is_active:
        raise ApiError(401, "invalid_token", "Invalid or revoked token")
    explicit = HA_SCOPES.intersection(token.scopes)
    if "ha.read" not in explicit or any(scope not in explicit for scope in scopes):
        raise forbidden("A dedicated Home Assistant token with explicit scopes is required", "insufficient_scope")
    if token.person_id is None:
        raise forbidden("Home Assistant tokens must be bound to one person", "ha_person_required")
    user = session.get(User, token.created_by) if token.created_by else None
    if user is None or not user.is_active:
        raise forbidden("Token creator is no longer active", "ha_owner_inactive")
    person = require_person_access(session, user, token.person_id, write=write)
    if not can_access_person(session, user, person.id, write=True):
        explicit = explicit.difference(WRITE_SCOPES)
    # Completing reminders requires the matching read permission as well.
    if "ha.reminders" not in explicit:
        explicit = explicit.difference({"ha.reminders.write"})
    if any(scope not in explicit for scope in scopes):
        raise forbidden("Token creator lacks the required access", "insufficient_scope")
    return HaAccess(person=person, user=user, capabilities=tuple(sorted(explicit)))
