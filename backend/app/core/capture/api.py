"""Capture API ("Erfassen und Prüfen"). Deterministic parts (create/edit/check/apply) work without AI.

AI extraction: ``POST /extract`` (document + kind) creates a capture in ``extracting`` and enqueues job
``capture.extract``. Local providers run directly; cloud providers need a confirmed egress preview first
(``POST /extract/preview`` -> dialog -> ``POST /extract`` with ``previewId`` + ``previewSha256``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, status
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import PreviewRequiredError, ProviderError
from app.core.ai.schemas import AiPreviewRead
from app.core.ai.service import ensure_allowed
from app.core.auth import CurrentUser, accessible_person_ids, require_person_access
from app.core.auth.models import User
from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.capture.extract import EXTRACT_JOB, MAX_ATTEMPTS, CaptureExtractError, ExtractionPlan, plan_extraction
from app.core.capture.models import Capture
from app.core.capture.service import build_context, learn_from_corrections, run_checks, schema_for
from app.core.documents.models import Document
from app.core.documents.service import get_document_text
from app.core.jobs.service import enqueue
from app.db import SessionDep, utcnow
from app.deps import RegistryDep
from app.errors import ApiError, bad_request, conflict, not_found
from app.plugins import Registry
from app.schemas import ApiModel, EntityRef, Page

__all__ = ["build_context", "router", "run_checks"]

router = APIRouter()

CaptureStatus = Literal["pending", "extracting", "review", "applied", "discarded", "error"]


class CaptureSchemaInfo(ApiModel):
    kind: str
    module: str
    document_kinds: list[str]
    body_areas: list[str] = Field(default_factory=list)
    schema_version: int
    label: dict[str, str]
    json_schema: dict[str, Any]


class CaptureRead(ApiModel):
    id: str
    person_id: str
    document_id: str | None
    module: str
    kind: str
    schema_version: int
    payload: dict[str, Any] = Field(validation_alias="payload_json")
    checks: list[CaptureCheck] = Field(validation_alias="checks_json")
    status: CaptureStatus
    method: str
    model: str | None
    error: str | None
    applied_refs: list[EntityRef] | None
    applied_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # additive (agent B)
    confirmed: list[str] = Field(default_factory=list, validation_alias="confirmed_json")
    strategy: str | None = None
    job_id: str | None = None
    has_extraction: bool = False


class CaptureCreate(ApiModel):
    person_id: str
    kind: str
    payload: dict[str, Any]
    document_id: str | None = None
    method: str = "manual"


class CapturePayloadUpdate(ApiModel):
    payload: dict[str, Any]


class CaptureExtractRequest(ApiModel):
    document_id: str
    kind: str
    preview_id: str | None = None
    preview_sha256: str | None = None


class CaptureExtractPreviewRequest(ApiModel):
    document_id: str
    kind: str


class CaptureExtractPreview(ApiModel):
    preview: AiPreviewRead
    strategy: str
    pages: int


class CaptureReviewUpdate(ApiModel):
    confirmed: list[str] = Field(max_length=5000)


class CaptureCounts(ApiModel):
    review: int
    extracting: int
    error: int


def _read(capture: Capture) -> CaptureRead:
    data = CaptureRead.model_validate(capture)
    data.has_extraction = bool(capture.extracted_json)
    return data


def _get(session: Session, user: User, capture_id: str, *, write: bool) -> Capture:
    capture = session.get(Capture, capture_id)
    if capture is None:
        raise not_found("capture")
    require_person_access(session, user, capture.person_id, write=write)
    return capture


def _scoped(session: Session, user: User, query: Any, person_id: str | None) -> Any:
    if person_id is not None:
        require_person_access(session, user, person_id)
        return query.where(Capture.person_id == person_id)
    ids = accessible_person_ids(session, user)
    return query if ids is None else query.where(Capture.person_id.in_(ids))


@router.get("/schemas", response_model=list[CaptureSchemaInfo])
def list_schemas(_user: CurrentUser, registry: RegistryDep) -> list[CaptureSchemaInfo]:
    return [
        CaptureSchemaInfo(
            kind=s.kind,
            module=s.module,
            document_kinds=list(s.document_kinds),
            body_areas=list(s.body_areas),
            schema_version=s.schema_version,
            label=dict(s.label),
            json_schema=s.json_schema(),
        )
        for s in registry.capture_schemas.values()
    ]


@router.get("/counts", response_model=CaptureCounts)
def capture_counts(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> CaptureCounts:
    query = _scoped(session, user, select(Capture.status, func.count()).group_by(Capture.status), person_id)
    rows: list[Any] = list(session.execute(query).all())
    counts: dict[str, int] = {str(r[0]): int(r[1]) for r in rows}
    return CaptureCounts(
        review=counts.get("review", 0), extracting=counts.get("extracting", 0), error=counts.get("error", 0)
    )


@router.get("", response_model=Page[CaptureRead])
def list_captures(
    user: CurrentUser,
    session: SessionDep,
    person_id: str | None = None,
    status_: CaptureStatus | None = Query(None, alias="status"),
    module: str | None = None,
    document_id: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[CaptureRead]:
    query = _scoped(session, user, select(Capture), person_id)
    if status_:
        query = query.where(Capture.status == status_)
    if module:
        query = query.where(Capture.module == module)
    if document_id:
        query = query.where(Capture.document_id == document_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(Capture.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[_read(c) for c in rows], total=total)


@router.post("", response_model=CaptureRead, status_code=status.HTTP_201_CREATED)
def create_capture(body: CaptureCreate, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> CaptureRead:
    """Create a capture from a fixed parser, barcode or manual JSON; runs normalize + checks."""
    require_person_access(session, user, body.person_id, write=True)
    schema = schema_for(registry, body.kind)
    if body.document_id:
        document = session.get(Document, body.document_id)
        if document is None or document.person_id != body.person_id:
            raise bad_request("invalid_document", "Document not found for this person")
    capture = Capture(
        person_id=body.person_id,
        document_id=body.document_id,
        module=schema.module,
        kind=schema.kind,
        schema_version=schema.schema_version,
        payload_json=body.payload,
        method=body.method,
        created_by=user.id,
    )
    session.add(capture)
    session.flush()
    run_checks(session, registry, user, capture)
    session.commit()
    return _read(capture)


# --- AI extraction -----------------------------------------------------------------------------
def _extract_target(
    session: Session, user: User, registry: Registry, document_id: str, kind: str
) -> tuple[Document, CaptureSchema[Any]]:
    document = session.get(Document, document_id)
    if document is None:
        raise not_found("document")
    require_person_access(session, user, document.person_id, write=True)
    schema = schema_for(registry, kind)
    if document.status in ("pending", "processing"):
        raise conflict("document_not_ready", "The document is still being processed")
    return document, schema


def _plan(
    session: Session, user: User, document: Document, schema: CaptureSchema[Any], *, with_images: bool = True
) -> ExtractionPlan:
    text = get_document_text(session, document.id)
    ctx = CaptureContext(
        person_id=document.person_id, user=user, document_id=document.id, document_text=text, session=session
    )
    try:
        plan = plan_extraction(session, schema, document, ctx, document.person_id, with_images=with_images)
    except CaptureExtractError as exc:
        raise ApiError(409, exc.code, f"Extraction not possible ({exc.code})") from exc
    ensure_allowed(session, plan.provider, document.person_id)
    return plan


@router.post("/extract/preview", response_model=CaptureExtractPreview, status_code=status.HTTP_201_CREATED)
def extract_preview(
    body: CaptureExtractPreviewRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> CaptureExtractPreview:
    """Egress preview of the extraction request (required before a cloud extraction)."""
    document, schema = _extract_target(session, user, registry, body.document_id, body.kind)
    plan = _plan(session, user, document, schema)
    try:
        row = egress.create_preview(
            session,
            provider=plan.provider,
            request=plan.request,
            purpose="capture.extract",
            person_id=document.person_id,
            user_id=user.id,
            context={"document_id": document.id, "kind": schema.kind, "strategy": plan.strategy},
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return CaptureExtractPreview(preview=egress.preview_read(session, row), strategy=plan.strategy, pages=plan.pages)


@router.post("/extract", response_model=CaptureRead, status_code=status.HTTP_202_ACCEPTED)
def extract(body: CaptureExtractRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> CaptureRead:
    """Start the AI extraction of a document (job ``capture.extract``); poll ``GET /capture/{id}``."""
    document, schema = _extract_target(session, user, registry, body.document_id, body.kind)
    egress_id: str | None = None
    strategy: str | None = None
    if body.preview_id:
        row = egress.confirm(
            session,
            preview_id=body.preview_id,
            sha256=body.preview_sha256 or "",
            user_id=user.id,
            purpose="capture.extract",
            person_id=document.person_id,
            context={"document_id": document.id, "kind": schema.kind},
        )
        egress_id, strategy = row.id, str(row.context_json.get("strategy") or "text")
    else:
        plan = _plan(session, user, document, schema, with_images=False)
        if not plan.provider.is_local:
            raise PreviewRequiredError("This extraction uses a cloud provider; confirm the egress preview first")
        strategy = plan.strategy
    capture = Capture(
        person_id=document.person_id,
        document_id=document.id,
        module=schema.module,
        kind=schema.kind,
        schema_version=schema.schema_version,
        payload_json={},
        checks_json=[],
        status="extracting",
        method="vision" if strategy == "vision" else "llm",
        strategy=strategy,
        created_by=user.id,
    )
    session.add(capture)
    session.flush()
    job = enqueue(
        session,
        EXTRACT_JOB,
        {"egress_id": egress_id} if egress_id else {},
        target=("capture", capture.id),
        person_id=document.person_id,
        max_attempts=MAX_ATTEMPTS,
    )
    capture.job_id = job.id
    session.commit()
    return _read(capture)


@router.post("/{capture_id}/retry", response_model=CaptureRead, status_code=status.HTTP_202_ACCEPTED)
def retry_extraction(capture_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> CaptureRead:
    """Run a failed local extraction again (cloud: start a new preview + extraction instead)."""
    capture = _get(session, user, capture_id, write=True)
    if capture.status != "error" or not capture.document_id:
        raise conflict("capture_not_retryable", "Only failed extractions of a document can be retried")
    document = session.get(Document, capture.document_id)
    if document is None:
        raise not_found("document")
    plan = _plan(session, user, document, schema_for(registry, capture.kind), with_images=False)
    if not plan.provider.is_local:
        raise PreviewRequiredError()
    capture.status, capture.error, capture.strategy = "extracting", None, plan.strategy
    job = enqueue(
        session, EXTRACT_JOB, {}, target=("capture", capture.id), person_id=capture.person_id, max_attempts=MAX_ATTEMPTS
    )
    capture.job_id = job.id
    session.commit()
    return _read(capture)


@router.get("/{capture_id}", response_model=CaptureRead)
def get_capture(capture_id: str, user: CurrentUser, session: SessionDep) -> CaptureRead:
    return _read(_get(session, user, capture_id, write=False))


@router.put("/{capture_id}/payload", response_model=CaptureRead)
def update_payload(
    capture_id: str, body: CapturePayloadUpdate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> CaptureRead:
    """User corrections in the review queue; checks run again."""
    capture = _get(session, user, capture_id, write=True)
    if capture.status in ("applied", "discarded", "extracting"):
        raise conflict("capture_closed", "Capture is already applied or discarded")
    capture.payload_json = body.payload
    run_checks(session, registry, user, capture)
    session.commit()
    return _read(capture)


@router.put("/{capture_id}/review", response_model=CaptureRead)
def update_review(capture_id: str, body: CaptureReviewUpdate, user: CurrentUser, session: SessionDep) -> CaptureRead:
    """Which fields (JSON pointers) a human has verified - unverified AI values stay violet dashed."""
    capture = _get(session, user, capture_id, write=True)
    if capture.status not in ("review", "error"):
        raise conflict("capture_closed", "Capture is not in review")
    capture.confirmed_json = sorted({p for p in body.confirmed if isinstance(p, str) and p.startswith("/")})
    session.commit()
    return _read(capture)


@router.post("/{capture_id}/apply", response_model=CaptureRead)
def apply_capture(capture_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> CaptureRead:
    """Human confirmation: write the payload into the module tables (never triggered by Thea/AI)."""
    capture = _get(session, user, capture_id, write=True)
    if capture.status != "review":
        raise conflict("capture_not_in_review", "Only captures in review can be applied")
    schema = schema_for(registry, capture.kind)
    ctx = build_context(session, user, capture)
    refs = schema.apply(schema.parse(capture.payload_json), ctx, session)
    capture.applied_refs = [r.model_dump(mode="json") for r in refs]
    capture.status, capture.applied_at = "applied", utcnow()
    learn_from_corrections(session, schema, capture, ctx)
    session.commit()
    return _read(capture)


@router.post("/{capture_id}/discard", response_model=CaptureRead)
def discard_capture(capture_id: str, user: CurrentUser, session: SessionDep) -> CaptureRead:
    capture = _get(session, user, capture_id, write=True)
    if capture.status == "applied":
        raise conflict("capture_closed", "Capture is already applied")
    capture.status = "discarded"
    session.commit()
    return _read(capture)
