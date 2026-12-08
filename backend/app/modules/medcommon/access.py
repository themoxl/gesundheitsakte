"""Access rule for data that belongs to no person (household items in the Hausapotheke, PZN cache).

Rule (documented in pharmacy/README.md):

* **read**: every logged-in user (same as the core rule for person-less entities in notes, links and
  search: ``entity.person_id is None`` -> no person check);
* **write**: admins and members with *write* access to at least one person (members with read-only grants
  cannot change shared household data).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.auth import accessible_person_ids
from app.core.auth.models import User
from app.errors import forbidden


def can_write_shared(session: Session, user: User) -> bool:
    if user.is_admin:
        return True
    return bool(accessible_person_ids(session, user, write=True))


def require_shared_write(session: Session, user: User) -> None:
    if not can_write_shared(session, user):
        raise forbidden("Write access to at least one person required", code="household_write_denied")
