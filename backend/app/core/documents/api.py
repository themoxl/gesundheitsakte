from __future__ import annotations

from dataclasses import asdict
from datetime import date

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import PreviewRequiredError, ProviderError
from app.core.ai.providers import HttpProvider
from app.core.ai.service import ensure_allowed, is_allowed
from app.core.auth import AdminUser, CurrentUser, accessible_person_ids, require_person_access
from app.core.auth.models import User
from app.core.documents import inbox, service, summary
from app.core.documents.contract import DocumentKind, DocumentStatus, DocumentText, UploadKind
from app.core.documents.files import INLINE_MIMES, content_disposition
from app.core.documents.models import Document, DocumentSummary
from app.core.documents.ocr import ocr_available
from app.core.documents.providers import KIND_LABEL_DE
from app.core.documents.schemas import (
    BatchReprocessResult,
    DocumentDetail,
    DocumentFacets,
    DocumentKindSuggestion,
    DocumentPageRead,
    DocumentRead,
    DocumentSettings,
    DocumentSettingsUpdate,
    DocumentSummaryAi,
    DocumentSummaryPoint,
    DocumentSummaryPreview,
    DocumentSummaryRead,
    DocumentSummaryStart,
    DocumentSummaryState,
    DocumentUpdate,
    DocumentUploadResult,
    FacetCount,
    InboxScanResult,
    InboxSettingsUpdate,
    InboxStatus,
    ReprocessResult,
)
from app.core.providers.models import Provider
from app.core.settings.service import get_setting, set_setting
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import ApiError, bad_request, not_found
from app.i18n import normalize_lang
from app.schemas import Page

router = APIRouter()
API = "/api/v1/documents"


def _read(document: Document) -> DocumentRead:
    data = DocumentRead.model_validate(document)
    data.file_url = f"{API}/{document.id}/file"
    return data


def _detail(document: Document) -> DocumentDetail:
    data = DocumentDetail(**_read(document).model_dump(by_alias=False))
    if document.kind == "other" and document.status == "ready":
        guess = service.guess_document_kind(document)
        if guess is not None:
            data.kind_suggestion = DocumentKindSuggestion.model_validate({"kind": guess.kind, "cues": list(guess.cues)})
    data.pages = [
        DocumentPageRead(
            page_no=p.page_no,
            width=p.width,
            height=p.height,
            text_source=p.text_source,
            has_text=bool(p.text and p.text.strip()),
            image_url=f"{API}/{document.id}/pages/{p.page_no}/image",
        )
        for p in document.pages
    ]
    return data


def _get(session: Session, user: User, document_id: str, *, write: bool = False) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise not_found("document")
    require_person_access(session, user, document.person_id, write=write)
    return document


@router.get("", response_model=Page[DocumentRead])
def list_documents(
    user: CurrentUser,
    session: SessionDep,
    person_id: str | None = None,
    kind: DocumentKind | None = None,
    status_: DocumentStatus | None = Query(None, alias="status"),
    provider_id: str | None = None,
    q: str | None = Query(None, description="Search in title and file name"),
    date_from: date | None = None,
    date_to: date | None = None,
    year: int | None = Query(None, ge=1900, le=2200, description="Document date (or upload date) in this year"),
    has_text: bool | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[DocumentRead]:
    query = _scoped(session, user, person_id)
    if year is not None:
        query = query.where(_year_expr() == year)
    if has_text is not None:
        query = query.where((Document.text_source != "none") if has_text else (Document.text_source == "none"))
    if kind:
        query = query.where(Document.kind == kind)
    if status_:
        query = query.where(Document.status == status_)
    if provider_id:
        query = query.where(Document.provider_id == provider_id)
    if q:
        query = query.where(or_(Document.title.ilike(f"%{q}%"), Document.original_filename.ilike(f"%{q}%")))
    if date_from:
        query = query.where(Document.document_date >= date_from)
    if date_to:
        query = query.where(Document.document_date <= date_to)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = (Document.document_date.desc().nulls_last(), Document.created_at.desc())
    rows = session.scalars(query.order_by(*order).limit(limit).offset(offset))
    return Page(items=[_read(d) for d in rows], total=total)


def _scoped(session: Session, user: User, person_id: str | None):
    query = select(Document)
    if person_id is not None:
        require_person_access(session, user, person_id)
        return query.where(Document.person_id == person_id)
    ids = accessible_person_ids(session, user)
    return query if ids is None else query.where(Document.person_id.in_(ids))


def _year_expr():
    return func.coalesce(extract("year", Document.document_date), extract("year", Document.created_at))


@router.get("/facets", response_model=DocumentFacets)
def document_facets(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> DocumentFacets:
    """Years, kinds and providers with counts - values for the list filters."""
    base = _scoped(session, user, person_id).subquery()
    year_col = func.coalesce(extract("year", base.c.document_date), extract("year", base.c.created_at))
    years = session.execute(select(year_col, func.count()).group_by(year_col).order_by(year_col.desc())).all()
    kinds = session.execute(select(base.c.kind, func.count()).group_by(base.c.kind)).all()
    providers = session.execute(
        select(Provider.id, Provider.name, func.count())
        .join(base, base.c.provider_id == Provider.id)
        .group_by(Provider.id, Provider.name)
        .order_by(Provider.name)
    ).all()
    total = session.scalar(select(func.count()).select_from(base)) or 0
    return DocumentFacets(
        years=[FacetCount(value=str(int(y)), label=str(int(y)), count=n) for y, n in years if y is not None],
        kinds=[FacetCount(value=k, label=KIND_LABEL_DE.get(k) or k, count=n) for k, n in sorted(kinds)],
        providers=[FacetCount(value=pid, label=name, count=n) for pid, name, n in providers],
        total=total,
    )


@router.get("/settings", response_model=DocumentSettings)
def get_document_settings(_admin: AdminUser, session: SessionDep, registry: RegistryDep) -> DocumentSettings:
    """Text recognition settings (admin)."""
    languages = get_setting(session, "documents.ocr_languages", default="deu+eng")
    return DocumentSettings(
        ocr_enabled=get_setting(session, "documents.ocr_enabled", default=True) is not False,
        ocr_languages=languages if isinstance(languages, str) else "deu+eng",
        ocr_available=ocr_available(),
        text_sources=[s.name for s in registry.text_sources],
    )


@router.put("/settings", response_model=DocumentSettings)
def update_document_settings(
    body: DocumentSettingsUpdate, admin: AdminUser, session: SessionDep, registry: RegistryDep
) -> DocumentSettings:
    if body.ocr_enabled is not None:
        set_setting(session, "documents.ocr_enabled", body.ocr_enabled)
    if body.ocr_languages is not None:
        set_setting(session, "documents.ocr_languages", body.ocr_languages)
    session.commit()
    return get_document_settings(admin, session, registry)


@router.post("/reprocess-batch", response_model=BatchReprocessResult, status_code=status.HTTP_202_ACCEPTED)
def reprocess_batch(
    user: CurrentUser, session: SessionDep, person_id: str | None = None, only_without_text: bool = True
) -> BatchReprocessResult:
    """Queue text recognition again, e.g. after installing OCR (default: only documents without text)."""
    if person_id is not None:
        require_person_access(session, user, person_id, write=True)
        query = select(Document).where(Document.person_id == person_id)
    else:
        ids = accessible_person_ids(session, user, write=True)
        query = select(Document) if ids is None else select(Document).where(Document.person_id.in_(ids))
    query = query.where(Document.status.in_(("ready", "error")))
    if only_without_text:
        query = query.where(or_(Document.text_source == "none", Document.status == "error"))
    queued = 0
    for document in session.scalars(query):
        service.reprocess_document(session, document)
        queued += 1
    session.commit()
    return BatchReprocessResult(queued=queued)


@router.get("/inbox", response_model=InboxStatus)
def inbox_status(_admin: AdminUser, session: SessionDep) -> InboxStatus:
    """Watch folder status (admin): folders per person, waiting files, last and next run."""
    return InboxStatus.model_validate(inbox.inbox_status(session))


@router.put("/inbox", response_model=InboxStatus)
def update_inbox(body: InboxSettingsUpdate, _admin: AdminUser, session: SessionDep) -> InboxStatus:
    inbox.save_settings(session, enabled=body.enabled, interval=body.interval, kind=body.kind)
    session.commit()
    return InboxStatus.model_validate(inbox.inbox_status(session))


@router.post("/inbox/scan", response_model=InboxScanResult)
def scan_inbox_now(_admin: AdminUser, session: SessionDep) -> InboxScanResult:
    """Import the watch folder now (also when the background polling is off)."""
    result = inbox.scan_inbox(session, settle_seconds=2.0)
    return InboxScanResult(**asdict(result))


@router.post(
    "",
    response_model=DocumentUploadResult,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": DocumentUploadResult, "description": "Duplicate: existing document returned"}},
)
def upload_document(
    response: Response,
    user: CurrentUser,
    session: SessionDep,
    file: UploadFile = File(...),
    person_id: str = Form(...),
    kind: UploadKind = Form("other"),
    title: str | None = Form(None),
    document_date: date | None = Form(None),
    provider_id: str | None = Form(None),
) -> DocumentUploadResult:
    person = require_person_access(session, user, person_id, write=True)
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("unknown_provider", "Unknown provider")
    try:
        stored = service.store_document(
            session,
            person,
            file.file,
            filename=file.filename or "upload",
            kind=kind,
            title=title or "",
            document_date=document_date,
            provider_id=provider_id,
            uploaded_by=user.id,
        )
    except service.UnsupportedDocument as exc:
        raise ApiError(415, "unsupported_file_type", str(exc)) from exc
    session.commit()
    if stored.duplicate:
        response.status_code = status.HTTP_200_OK
    return DocumentUploadResult(document=_read(stored.document), duplicate=stored.duplicate)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: str, user: CurrentUser, session: SessionDep) -> DocumentDetail:
    return _detail(_get(session, user, document_id))


@router.patch("/{document_id}", response_model=DocumentRead)
def update_document(document_id: str, body: DocumentUpdate, user: CurrentUser, session: SessionDep) -> DocumentRead:
    document = _get(session, user, document_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    if changes.get("provider_id") and session.get(Provider, changes["provider_id"]) is None:
        raise bad_request("unknown_provider", "Unknown provider")
    for key, value in changes.items():
        if key in {"kind", "title"} and value is None:
            continue
        setattr(document, key, value)  # metadata only - the original file is never touched or renamed
        if key == "kind":
            document.kind_auto = False  # a person chose (or confirmed) the kind
    session.commit()
    return _read(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: str, user: CurrentUser, session: SessionDep) -> None:
    document = _get(session, user, document_id, write=True)
    service.delete_document(session, document)
    session.commit()


@router.get("/{document_id}/file", response_class=FileResponse)
def download_document(document_id: str, user: CurrentUser, session: SessionDep, download: bool = False) -> FileResponse:
    document = _get(session, user, document_id)
    path = service.document_path(session, document)
    if not path.is_file():
        raise ApiError(404, "file_missing", "Original file is missing in DATA_DIR")
    inline = document.mime in INLINE_MIMES and not download
    media_type = document.mime if document.mime in INLINE_MIMES else "application/octet-stream"
    name = document.original_filename or path.name
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Content-Disposition": content_disposition(name, inline), "Cache-Control": "private, no-store"},
    )


@router.get("/{document_id}/text", response_model=DocumentText)
def document_text(document_id: str, user: CurrentUser, session: SessionDep) -> DocumentText:
    document = _get(session, user, document_id)
    return service.get_document_text(session, document.id)


@router.get("/{document_id}/pages/{page_no}/image", response_class=FileResponse)
def page_image(
    document_id: str, page_no: int, user: CurrentUser, session: SessionDep, dpi: int = Query(150, ge=36, le=600)
) -> FileResponse:
    document = _get(session, user, document_id)
    try:
        path = service.render_page_image(session, document.id, page_no, dpi)
    except ValueError as exc:
        raise ApiError(404, "page_not_found", "Page out of range") from exc
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{document_id}/pages/{page_no}/thumb", response_class=FileResponse)
def page_thumbnail(
    document_id: str, page_no: int, user: CurrentUser, session: SessionDep, width: int = Query(240, ge=48, le=800)
) -> FileResponse:
    """Small JPEG preview of a page (cached under derived/)."""
    document = _get(session, user, document_id)
    try:
        path = service.render_thumbnail(session, document.id, page_no, width)
    except ValueError as exc:
        raise ApiError(404, "page_not_found", "Page out of range") from exc
    except OSError as exc:
        raise ApiError(404, "file_missing", "Original file is missing in DATA_DIR") from exc
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{document_id}/reprocess", response_model=ReprocessResult, status_code=status.HTTP_202_ACCEPTED)
def reprocess(document_id: str, user: CurrentUser, session: SessionDep) -> ReprocessResult:
    document = _get(session, user, document_id, write=True)
    job_id = service.reprocess_document(session, document)
    session.commit()
    return ReprocessResult(job_id=job_id)


# --- AI summary ("KI-Zusammenfassung", app/core/documents/summary.py) ------------------------------
def _summary_read(row: DocumentSummary, current_hash: str) -> DocumentSummaryRead:
    return DocumentSummaryRead(
        state=row.state,  # type: ignore[arg-type]
        error=row.error,
        job_id=row.job_id,
        summary=row.summary,
        points=[DocumentSummaryPoint.model_validate(p) for p in row.points_json or []],
        warnings=list(row.warnings_json or []),
        provider=row.provider_name,
        model=row.model,
        is_local=row.is_local,
        stale=row.state == "ready" and bool(row.text_sha256) and row.text_sha256 != current_hash,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _summary_ai(session: Session, document: Document) -> DocumentSummaryAi:
    provider = summary.provider_for(session, document.person_id)
    if provider is None:
        return DocumentSummaryAi()
    allowed = is_allowed(session, provider, document.person_id)
    return DocumentSummaryAi(
        available=allowed,
        requires_preview=not provider.is_local,
        blocked=not allowed,
        provider=provider.name,
        model=provider.model,
        is_local=provider.is_local,
    )


def _summary_provider(session: Session, document: Document) -> HttpProvider:
    if document.status != "ready" or not summary.has_text(summary.page_texts(document)):
        raise ApiError(409, "no_text", "The document has no recognised text yet")
    provider = summary.provider_for(session, document.person_id)
    if provider is None:
        raise ApiError(409, "ai_off", "No AI provider is configured")
    ensure_allowed(session, provider, document.person_id)
    return provider


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


@router.get("/{document_id}/summary", response_model=DocumentSummaryState)
def get_summary(document_id: str, user: CurrentUser, session: SessionDep) -> DocumentSummaryState:
    """The AI summary of a document (if any) and whether one can be requested now."""
    document = _get(session, user, document_id)
    pages = summary.page_texts(document)
    row = summary.summary_for(session, document.id)
    return DocumentSummaryState(
        summary=_summary_read(row, summary.text_hash(pages)) if row else None,
        ai=_summary_ai(session, document),
        has_text=document.status == "ready" and summary.has_text(pages),
    )


@router.post(
    "/{document_id}/summary/preview", response_model=DocumentSummaryPreview, status_code=status.HTTP_201_CREATED
)
def preview_summary(document_id: str, user: CurrentUser, session: SessionDep) -> DocumentSummaryPreview:
    """Egress preview of the summary request (needed for cloud providers: exactly this package is sent)."""
    document = _get(session, user, document_id, write=True)
    provider = _summary_provider(session, document)
    pages = summary.page_texts(document)
    lang = _lang(session, user)
    try:
        row = egress.create_preview(
            session,
            provider=provider,
            request=summary.build_request(session, document, pages, lang),
            purpose=summary.PURPOSE,
            person_id=document.person_id,
            user_id=user.id,
            context=summary.egress_context(document, pages),
        )
    except ProviderError as exc:
        raise bad_request(f"ai_{exc.code}", exc.message) from exc
    session.commit()
    return DocumentSummaryPreview(preview=egress.preview_read(session, row))


@router.post("/{document_id}/summary", response_model=DocumentSummaryRead, status_code=status.HTTP_202_ACCEPTED)
def start_summary(
    document_id: str, body: DocumentSummaryStart, user: CurrentUser, session: SessionDep
) -> DocumentSummaryRead:
    """Queue the AI summary (local provider directly; cloud provider only with the confirmed preview)."""
    document = _get(session, user, document_id, write=True)
    provider = _summary_provider(session, document)
    pages = summary.page_texts(document)
    egress_id = None
    if body.preview_id:
        confirmed = egress.confirm(
            session,
            preview_id=body.preview_id,
            sha256=body.preview_sha256 or "",
            user_id=user.id,
            purpose=summary.PURPOSE,
            person_id=document.person_id,
            context=summary.egress_context(document, pages),
        )
        egress_id = confirmed.id
    elif not provider.is_local:
        raise PreviewRequiredError()
    row = summary.start(
        session, document, provider=provider, user_id=user.id, lang=_lang(session, user), egress_id=egress_id
    )
    session.commit()
    return _summary_read(row, summary.text_hash(pages))


@router.delete("/{document_id}/summary", status_code=status.HTTP_204_NO_CONTENT)
def delete_summary(document_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Remove the AI summary (not while it is being made)."""
    document = _get(session, user, document_id, write=True)
    row = summary.summary_for(session, document.id)
    if row is not None and row.state not in ("queued", "running"):
        session.delete(row)
        session.commit()
