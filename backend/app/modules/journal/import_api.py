"""Preview and idempotent commit of local workout and sleep exports."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, require_person_access
from app.db import SessionDep
from app.errors import ApiError, bad_request, conflict
from app.modules.journal.importer import (
    ActivityCandidate,
    ActivityImportError,
    ActivityImportLimit,
    ActivityKind,
    ActivityParseResult,
    JournalImportFormat,
    activity_source,
    parse_activity_import,
)
from app.modules.journal.models import JournalEvent
from app.schemas import ApiModel

router = APIRouter(prefix="/import")
PREVIEW_LIMIT = 100
Status = Literal["new", "duplicate", "invalid"]


class JournalImportItem(ApiModel):
    kind: ActivityKind
    title: str
    start_at: datetime | None
    end_at: datetime | None
    source: str
    source_ref: str | None
    status: Status
    error: str | None


class JournalImportPreview(ApiModel):
    total: int
    new_count: int
    duplicate_count: int
    invalid_count: int
    ignored_count: int
    items: list[JournalImportItem]


class JournalImportResult(ApiModel):
    total: int
    created_count: int
    duplicate_count: int
    invalid_count: int
    ignored_count: int


def _parse(file: UploadFile, format: JournalImportFormat) -> ActivityParseResult:
    try:
        return parse_activity_import(file.file, format)
    except ActivityImportLimit as exc:
        raise ApiError(413, "journal_import_too_large", "Activity export exceeds the import limit") from exc
    except ActivityImportError as exc:
        raise bad_request("invalid_journal_import", "Invalid activity export") from exc


def _known(session: Session, person_id: str, format: JournalImportFormat) -> set[str]:
    return {
        ref
        for ref in session.scalars(
            select(JournalEvent.source_ref).where(
                JournalEvent.person_id == person_id,
                JournalEvent.source == activity_source(format),
                JournalEvent.source_ref.is_not(None),
            )
        )
        if ref is not None
    }


def _classify(candidates: list[ActivityCandidate], known: set[str]) -> list[tuple[ActivityCandidate, Status]]:
    """Classify both database duplicates and repeats within the same export."""
    classified: list[tuple[ActivityCandidate, Status]] = []
    for candidate in candidates:
        status: Status
        if (
            candidate.error is not None
            or not candidate.source_ref
            or candidate.start_at is None
            or candidate.end_at is None
        ):
            status = "invalid"
        elif candidate.source_ref in known:
            status = "duplicate"
        else:
            status = "new"
            known.add(candidate.source_ref)
        classified.append((candidate, status))
    return classified


def _counts(classified: list[tuple[ActivityCandidate, Status]]) -> tuple[int, int, int]:
    new, duplicate, invalid = (
        sum(status == target for _, status in classified) for target in ("new", "duplicate", "invalid")
    )
    return new, duplicate, invalid


@router.post("/preview", response_model=JournalImportPreview)
def preview_activity(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    format: Annotated[JournalImportFormat, Form()],
    file: Annotated[UploadFile, File()],
) -> JournalImportPreview:
    """Validate the export and show a bounded sample. Nothing is persisted."""
    person = require_person_access(session, user, person_id, write=True)
    parsed = _parse(file, format)
    classified = _classify(parsed.candidates, _known(session, person.id, format))
    new, duplicate, invalid = _counts(classified)
    items = [
        JournalImportItem(
            kind=item.kind,
            title=item.title,
            start_at=item.start_at,
            end_at=item.end_at,
            source=item.source,
            source_ref=item.source_ref,
            status=state,
            error=item.error,
        )
        for item, state in classified[:PREVIEW_LIMIT]
    ]
    return JournalImportPreview(
        total=len(classified),
        new_count=new,
        duplicate_count=duplicate,
        invalid_count=invalid,
        ignored_count=parsed.ignored_count,
        items=items,
    )


def _commit(session: Session, person_id: str, user_id: str, classified: list[tuple[ActivityCandidate, Status]]) -> None:
    pending = 0
    for candidate, status in classified:
        if status != "new" or candidate.start_at is None:
            continue
        session.add(
            JournalEvent(
                person_id=person_id,
                kind=candidate.kind,
                title=candidate.title,
                start_at=candidate.start_at,
                end_at=candidate.end_at,
                description=None,
                tags=[],
                source=candidate.source,
                source_ref=candidate.source_ref,
                details_json=candidate.details,
                created_by=user_id,
            )
        )
        pending += 1
        if pending >= 1000:
            session.flush()
            pending = 0
    session.commit()


@router.post("/commit", response_model=JournalImportResult)
def commit_activity(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    format: Annotated[JournalImportFormat, Form()],
    file: Annotated[UploadFile, File()],
) -> JournalImportResult:
    """Revalidate and import the supplied file. Existing events and notes are never updated."""
    person = require_person_access(session, user, person_id, write=True)
    parsed = _parse(file, format)
    pid, uid = person.id, user.id
    classified = _classify(parsed.candidates, _known(session, pid, format))
    try:
        _commit(session, pid, uid, classified)
    except IntegrityError:
        # A concurrent importer may have committed between the preflight and insert.
        # Recheck once, with a clean transaction. Never overwrite an existing event.
        session.rollback()
        classified = _classify(parsed.candidates, _known(session, pid, format))
        try:
            _commit(session, pid, uid, classified)
        except IntegrityError as exc:
            session.rollback()
            raise conflict("journal_import_conflict", "Activity import conflicts with existing entries") from exc
    new, duplicate, invalid = _counts(classified)
    return JournalImportResult(
        total=len(classified),
        created_count=new,
        duplicate_count=duplicate,
        invalid_count=invalid,
        ignored_count=parsed.ignored_count,
    )
