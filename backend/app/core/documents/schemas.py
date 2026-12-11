from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.core.ai.schemas import AiPreviewRead
from app.core.documents.contract import DocumentKind, DocumentStatus, UploadKind
from app.schemas import ApiModel


class DocumentPageRead(ApiModel):
    page_no: int
    width: float | None
    height: float | None
    text_source: str
    has_text: bool = False
    image_url: str | None = None


class DocumentRead(ApiModel):
    id: str
    person_id: str
    kind: DocumentKind
    kind_auto: bool = False  # kind set by the text-based guess (upload "automatisch erkennen"), not yet confirmed
    title: str
    document_date: date | None
    provider_id: str | None
    original_filename: str
    sha256: str
    mime: str
    size_bytes: int
    page_count: int
    text_source: str
    status: DocumentStatus
    error: str | None
    created_at: datetime
    updated_at: datetime
    file_url: str = ""


class DocumentKindSuggestion(ApiModel):
    """Kind suggested by the recognised text (local rules) for a document still filed as "other"."""

    kind: DocumentKind
    cues: list[str]  # words it was recognised by, strongest first


class DocumentDetail(DocumentRead):
    pages: list[DocumentPageRead] = Field(default_factory=list)
    kind_suggestion: DocumentKindSuggestion | None = None


class DocumentUpdate(ApiModel):
    kind: DocumentKind | None = None
    title: str | None = Field(default=None, max_length=300)
    document_date: date | None = None
    provider_id: str | None = None


class DocumentUploadResult(ApiModel):
    document: DocumentRead
    duplicate: bool


class ReprocessResult(ApiModel):
    job_id: str


class FacetCount(ApiModel):
    value: str
    label: str = ""
    count: int


class DocumentFacets(ApiModel):
    """Filter values for the documents list (counts within the accessible documents)."""

    years: list[FacetCount]
    kinds: list[FacetCount]
    providers: list[FacetCount]
    total: int


class DocumentSettings(ApiModel):
    ocr_enabled: bool
    ocr_languages: str
    ocr_available: bool  # OCRmyPDF found (python -m ocrmypdf or on PATH)
    text_sources: list[str]  # registered sources in priority order


class DocumentSettingsUpdate(ApiModel):
    ocr_enabled: bool | None = None
    ocr_languages: str | None = Field(default=None, pattern=r"^[a-z_]{3,8}(\+[a-z_]{3,8}){0,5}$")


class BatchReprocessResult(ApiModel):
    queued: int


class InboxFolder(ApiModel):
    person_id: str
    slug: str
    name: str
    files: int


class InboxLastRun(ApiModel):
    at: datetime
    imported: int = 0
    duplicates: int = 0
    unassigned: int = 0
    failed: int = 0
    waiting: int = 0


class InboxStatus(ApiModel):
    enabled: bool
    interval: int
    kind: UploadKind
    path: str
    folders: list[InboxFolder]
    unknown_files: int
    unassigned_files: int
    failed_files: int
    last_run: InboxLastRun | None
    next_run: datetime | None


class InboxSettingsUpdate(ApiModel):
    enabled: bool | None = None
    interval: int | None = Field(default=None, ge=15, le=86400)
    kind: UploadKind | None = None


class InboxScanResult(ApiModel):
    imported: int
    duplicates: int
    unassigned: int
    failed: int
    waiting: int
    busy: bool
    document_ids: list[str]


# --- AI summary ("KI-Zusammenfassung") -------------------------------------------------------------
class DocumentSummaryPoint(ApiModel):
    text: str
    page: int | None = None
    quote: str | None = None  # verbatim passage of the document (checked against the page text)


class DocumentSummaryRead(ApiModel):
    state: Literal["queued", "running", "ready", "error"]
    error: str | None = None  # stable code: ai_off, local_only, preview_stale, rejected, no_text, timeout ...
    job_id: str | None = None
    summary: str = ""
    points: list[DocumentSummaryPoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    is_local: bool = True
    stale: bool = False  # the text was recognised again after the summary was made
    created_at: datetime
    updated_at: datetime


class DocumentSummaryAi(ApiModel):
    """Whether a summary can be requested now (and how)."""

    available: bool = False  # provider configured and allowed for this person
    requires_preview: bool = False  # cloud provider: egress preview first
    blocked: bool = False  # "Nur lokal" blocks the configured cloud provider
    provider: str | None = None
    model: str | None = None
    is_local: bool | None = None


class DocumentSummaryState(ApiModel):
    summary: DocumentSummaryRead | None = None
    ai: DocumentSummaryAi
    has_text: bool = False


class DocumentSummaryStart(ApiModel):
    preview_id: str | None = None
    preview_sha256: str | None = None


class DocumentSummaryPreview(ApiModel):
    preview: AiPreviewRead
