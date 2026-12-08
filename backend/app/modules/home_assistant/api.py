"""Home Assistant API, mounted at ``/api/v1/home_assistant``.

Each bridge operation checks the current permissions of a dedicated token's
owner. Person, scope, and destination cannot be selected by the request body.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query

from app.core.auth import LOGIN_TICKET_SECONDS, ApiToken, issue_login_ticket, token_auth
from app.core.ingest.contract import IngestResult
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import ApiError, not_found
from app.modules.home_assistant.ai import router as ai_router
from app.modules.home_assistant.auth import require_ha_access
from app.modules.home_assistant.package import router as package_router
from app.modules.home_assistant.schemas import (
    HaCategory,
    HaJournalCreate,
    HaJournalCreated,
    HaLoginLink,
    HaReminderCompleted,
    HaSnapshot,
    HaStatus,
)
from app.modules.home_assistant.service import complete_reminder, ha_snapshot, ha_status
from app.modules.journal.service import event_url, record_home_assistant_event

router = APIRouter()
HaToken = Annotated[ApiToken, Depends(token_auth("ha.read"))]


@router.get("/status", response_model=HaStatus)
def get_status(token: HaToken, session: SessionDep) -> HaStatus:
    """Verify native integration credentials and return effective capabilities."""
    return ha_status(session, require_ha_access(session, token))


@router.get("/snapshot", response_model=HaSnapshot)
def get_snapshot(
    token: HaToken,
    session: SessionDep,
    registry: RegistryDep,
    category: Annotated[list[HaCategory] | None, Query()] = None,
    include_reminders: bool = False,
) -> HaSnapshot:
    """Latest person-bound data for granted categories only.

    Repeated ``category`` filters may narrow the token's permissions. Unknown
    categories are invalid; categories not granted are omitted. Omitting the
    filter returns every granted category, never an unrestricted export.
    The open-reminder list (including titles) requires explicit inclusion.
    """
    return ha_snapshot(session, registry, require_ha_access(session, token), category, include_reminders)


@router.post("/login-link", response_model=HaLoginLink)
def create_login_link(token: HaToken, session: SessionDep) -> HaLoginLink:
    """One-time link (60 s) for the Home Assistant sidebar panel: the whole app, logged in as the token's creator.

    Needs the explicit ``ha.login`` scope. The link works once; revoking the token or deactivating
    the creator stops it, and the session then has exactly the creator's rights, nothing more.
    """
    access = require_ha_access(session, token, "ha.login")
    return HaLoginLink(path=issue_login_ticket(access.user, token), expires_in=LOGIN_TICKET_SECONDS)


@router.post("/reminders/{reminder_id}/complete", response_model=HaReminderCompleted)
def mark_reminder_complete(reminder_id: str, token: HaToken, session: SessionDep) -> HaReminderCompleted:
    """Complete an existing reminder; this never means that a medication was administered."""
    access = require_ha_access(session, token, "ha.reminders", "ha.reminders.write", write=True)
    return complete_reminder(session, access, reminder_id)


@router.post("/journal", response_model=HaJournalCreated)
def create_journal_event(body: HaJournalCreate, token: HaToken, session: SessionDep) -> HaJournalCreated:
    """Record an explicitly observed non-medication activity/event with external source provenance."""
    access = require_ha_access(session, token, "ha.journal.write", write=True)
    event, created = record_home_assistant_event(
        session,
        person_id=access.person.id,
        user_id=access.user.id,
        kind=body.kind,
        title=body.title,
        start_at=body.start_at,
        end_at=body.end_at,
        description=body.description,
        tags=body.tags,
        source_ref=body.source_ref,
    )
    session.commit()
    return HaJournalCreated(id=event.id, path=event_url(event.id), created=created)


@router.post("/ingest", response_model=IngestResult)
def ingest_measurement(
    payload: Annotated[Any, Body()],
    token: HaToken,
    session: SessionDep,
    registry: RegistryDep,
) -> IngestResult:
    """Forward explicitly scoped sensor measurements through the existing deduplicating HA adapter.

    The dedicated ``ha.ingest`` scope cannot authenticate at the legacy
    generic ingest API. Person-bound tokens still pass the legacy adapter's
    own person/mapping restrictions without broadening the authentication.
    """
    access = require_ha_access(session, token, "ha.ingest", write=True)
    adapter = registry.ingest_adapters.get("home-assistant")
    if adapter is None:
        raise not_found("ingest adapter")
    records: list[Any] = [payload]
    if isinstance(payload, list):
        records.extend(payload)
    elif isinstance(payload, dict) and isinstance(payload.get("states"), list):
        records.extend(payload["states"])
    if len(records) > 1001:
        raise ApiError(400, "ha_ingest_too_many", "At most 1000 sensor states per request")
    for record in records:
        if not isinstance(record, dict):
            continue
        for field in ("person_id", "personId"):
            if field in record and record[field] is not None and record[field] != access.person.id:
                raise ApiError(403, "token_person_mismatch", "Token is bound to another person")
    result = adapter.ingest(payload, token, session)
    session.commit()
    return result


router.include_router(ai_router)
router.include_router(package_router)
