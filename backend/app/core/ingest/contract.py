"""Ingest contract (plan.md §9): ``POST /api/v1/ingest/{adapter}`` with an API token (scope ``ingest``).

An adapter only translates a foreign format into internal rows (usually observations via
:func:`app.core.observations.service.upsert_observation`). Sending the same data twice must be harmless.
If ``token.person_id`` is set the adapter must only write that person (use :func:`resolve_ingest_person`).
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import Field
from sqlalchemy.orm import Session

from app.core.auth.deps import require_person_access, require_token_owner
from app.core.auth.models import ApiToken
from app.core.persons.models import Person
from app.errors import ApiError
from app.schemas import ApiModel


class IngestResult(ApiModel):
    accepted: int = 0
    duplicates: int = 0
    rejected: int = 0
    created_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)  # short, no values


@runtime_checkable
class IngestAdapter(Protocol):
    name: str  # URL segment, e.g. "health-auto-export"
    description: str

    def ingest(self, payload: Any, token: ApiToken, session: Session) -> IngestResult:
        """``payload`` is the parsed JSON body. Do not commit; the endpoint commits."""
        ...


def resolve_ingest_person(session: Session, token: ApiToken, requested: str | None) -> Person:
    """Check the token owner's current write access and return the target person."""
    owner = require_token_owner(session, token)
    if token.person_id is not None:
        if requested is not None and requested != token.person_id:
            raise ApiError(403, "token_person_mismatch", "Token is bound to another person")
        return require_person_access(session, owner, token.person_id, write=True)
    if not owner.is_admin:
        raise ApiError(403, "admin_required", "Tokens without person need an admin owner")
    if requested is None:
        raise ApiError(400, "person_required", "person_id required for tokens without person")
    return require_person_access(session, owner, requested, write=True)
