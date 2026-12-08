"""API models of the review data (marks, comments, checklist, templates, progress, own summary, JSON backup).

All names carry the ``Imaging`` prefix (unique OpenAPI model names, ``tests/test_openapi.py``)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from app.core.notes.schemas import normalize_tags
from app.schemas import ApiModel

ImagingCommentScope = Literal["slice", "range", "series", "study"]
ImagingCommentLevel = Literal["info", "interesting", "flagged", "question"]
ImagingCommentKind = Literal["user", "ai"]
ImagingChecklistAnswer = Literal["open", "yes", "no", "unclear"]
ImagingSeriesStatus = Literal["unseen", "viewed", "complete"]

REVIEW_FORMAT = "gesundheitsakte.imaging-review"
REVIEW_VERSION = 1
MAX_TEXT = 20000
MAX_TITLE = 120
MAX_AI_MODEL = 160
MAX_QUESTIONS = 200


class ImagingShape(ApiModel):
    """Point or rectangle on a slice, normalised to 0..1 (origin top left)."""

    kind: Literal["point", "rect"] = "point"
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float | None = Field(default=None, ge=0, le=1)
    h: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _rect(self) -> Self:
        if self.kind == "rect":
            if self.w is None or self.h is None:
                raise ValueError("a rect needs w and h")
            if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
                raise ValueError("the rect must lie inside the image")
        else:
            self.w = self.h = None
        return self


# --- marks ------------------------------------------------------------------------------------------
class ImagingMarkCreate(ApiModel):
    series_id: str
    index: int = Field(ge=0)
    sop_uid: str | None = Field(default=None, max_length=64)
    frame: int = Field(default=0, ge=0)


class ImagingMarkRead(ApiModel):
    id: str
    study_id: str
    series_id: str
    index: int
    sop_uid: str | None
    frame: int
    series_label: str
    series_number: int | None
    frame_count: int
    comment_count: int  # comments that apply to exactly this slice (slice + range scope)
    comment_preview: str | None  # first line of the first such comment
    created_at: datetime


# --- comments ---------------------------------------------------------------------------------------
def _tags(value: list[str] | None) -> list[str] | None:
    return None if value is None else normalize_tags(value)


def normalize_title(value: object) -> object:
    """Short heading of a comment: whitespace collapsed to one line, empty -> ``None``."""
    if isinstance(value, str):
        return " ".join(value.split()) or None
    return value


class ImagingCommentCreate(ApiModel):
    """A new comment. ``kind = "ai"`` saves an answer of ``/imaging/ai/ask`` (or one of its image points) exactly
    as returned: ``text`` and ``ai_model`` unchanged plus the returned ``signature`` as ``ai_signature``
    (400 ``imaging_ai_signature`` otherwise). For ``kind = "user"`` ``ai_signature`` and ``ai_model`` are ignored."""

    scope: ImagingCommentScope = "slice"
    series_id: str | None = None
    from_index: int | None = Field(default=None, ge=0)
    to_index: int | None = Field(default=None, ge=0)
    sop_uid: str | None = Field(default=None, max_length=64)
    frame: int | None = Field(default=None, ge=0)
    shape: ImagingShape | None = None
    title: str | None = Field(default=None, max_length=MAX_TITLE)  # short heading ("Halsgefäße")
    kind: ImagingCommentKind = "user"
    ai_signature: str | None = Field(default=None, max_length=128)  # required for kind "ai" (from /ai/ask)
    ai_model: str | None = Field(default=None, max_length=MAX_AI_MODEL)  # kind "ai": ``aiModel`` of the answer
    level: ImagingCommentLevel = "info"
    tags: list[str] = Field(default_factory=list)
    text: str = Field(default="", max_length=MAX_TEXT)

    @field_validator("title", mode="before")
    @classmethod
    def _normalize_title(cls, value: object) -> object:
        return normalize_title(value)

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)


class ImagingCommentUpdate(ApiModel):
    """Partial update (``exclude_unset``); changing ``scope`` re-validates series and indices. ``title`` null or
    empty removes the heading. The text of a saved AI answer (``kind = "ai"``) cannot change (400
    ``imaging_ai_text_locked``); its title, level, tags, shape and scope can."""

    scope: ImagingCommentScope | None = None
    series_id: str | None = None
    from_index: int | None = Field(default=None, ge=0)
    to_index: int | None = Field(default=None, ge=0)
    sop_uid: str | None = Field(default=None, max_length=64)
    frame: int | None = Field(default=None, ge=0)
    shape: ImagingShape | None = None
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    level: ImagingCommentLevel | None = None
    tags: list[str] | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT)

    @field_validator("title", mode="before")
    @classmethod
    def _normalize_title(cls, value: object) -> object:
        return normalize_title(value)

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, value: list[str] | None) -> list[str] | None:
        return _tags(value)


class ImagingCommentRead(ApiModel):
    id: str
    study_id: str
    person_id: str
    series_id: str | None
    series_label: str | None
    scope: ImagingCommentScope
    from_index: int | None
    to_index: int | None
    sop_uid: str | None
    frame: int | None
    shape: ImagingShape | None
    title: str | None
    kind: ImagingCommentKind
    ai_model: str | None  # kind "ai": provider · model that wrote the text
    level: ImagingCommentLevel
    tags: list[str]
    text: str
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class ImagingTagCount(ApiModel):
    tag: str
    count: int


# --- checklist --------------------------------------------------------------------------------------
class ImagingChecklistQuestion(ApiModel):
    """A question of a template (or of the builder): ``id`` keeps the answer when an existing item is kept."""

    id: str | None = Field(default=None, max_length=64)
    question: str = Field(min_length=1, max_length=500)
    hint: str = Field(default="", max_length=4000)

    @field_validator("question", "hint")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class ImagingChecklistPut(ApiModel):
    """The whole question list of a study (builder): kept ids keep their answers, missing ones are removed."""

    items: list[ImagingChecklistQuestion] = Field(max_length=MAX_QUESTIONS)


class ImagingChecklistItemUpdate(ApiModel):
    answer: ImagingChecklistAnswer | None = None
    note: str | None = Field(default=None, max_length=MAX_TEXT)


class ImagingChecklistItemRead(ApiModel):
    id: str
    study_id: str
    position: int
    question: str
    hint: str
    answer: ImagingChecklistAnswer
    note: str
    answered_at: datetime | None
    updated_at: datetime


class ImagingChecklistTemplateCreate(ApiModel):
    person_id: str
    name: str = Field(min_length=1, max_length=200)
    questions: list[ImagingChecklistQuestion] = Field(min_length=1, max_length=MAX_QUESTIONS)


class ImagingChecklistTemplateUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    questions: list[ImagingChecklistQuestion] | None = Field(default=None, min_length=1, max_length=MAX_QUESTIONS)


class ImagingChecklistTemplateRead(ApiModel):
    id: str  # "default" for the built-in template
    person_id: str | None
    name: str
    builtin: bool
    questions: list[ImagingChecklistQuestion]
    updated_at: datetime | None


# --- progress ---------------------------------------------------------------------------------------
class ImagingProgressViewed(ApiModel):
    """Viewed stack positions reported by the viewer (batched while scrolling)."""

    indices: list[int] = Field(default_factory=list, max_length=5000)
    ranges: list[tuple[int, int]] = Field(default_factory=list, max_length=2000)


class ImagingSeriesProgressRead(ApiModel):
    series_id: str
    frame_count: int
    viewed_count: int
    status: ImagingSeriesStatus
    viewed: list[list[int]]  # merged closed ranges [[low, high], ...]
    first_viewed_at: datetime | None
    last_viewed_at: datetime | None
    completed_at: datetime | None


class ImagingProgressRead(ApiModel):
    study_id: str
    series: list[ImagingSeriesProgressRead]
    series_total: int
    series_viewed: int  # at least one slice seen (includes complete)
    series_complete: int
    frames_total: int
    frames_viewed: int


# --- review header + backup -------------------------------------------------------------------------
class ImagingSummaryPut(ApiModel):
    summary: str = Field(default="", max_length=MAX_TEXT)


class ImagingReviewRead(ApiModel):
    study_id: str
    summary: str
    summary_updated_at: datetime | None
    exported_at: datetime | None  # "zuletzt gesichert"
    imported_at: datetime | None
    last_change_at: datetime | None  # newest change of marks, comments, checklist or summary
    changed_since_export: bool
    mark_count: int
    comment_count: int
    checklist_total: int
    checklist_open: int


class ImagingExportStudy(ApiModel):
    study_uid: str = Field(max_length=64)
    label: str = ""
    study_date: date | None = None


class ImagingExportSeries(ApiModel):
    series_uid: str = Field(max_length=64)
    series_number: int | None = None
    label: str = ""
    frame_count: int = 0


class ImagingExportMark(ApiModel):
    series_uid: str = Field(max_length=64)
    index: int = Field(ge=0)
    sop_uid: str | None = Field(default=None, max_length=64)
    frame: int = Field(default=0, ge=0)
    created_at: datetime | None = None


class ImagingExportComment(ApiModel):
    """A comment in the backup. ``kind = "ai"`` marks a saved AI answer (``ai_model`` = provider · model); on import
    it keeps that label only if its text and title still pass the answer guard (otherwise it is skipped)."""

    id: str = Field(min_length=1, max_length=64)
    scope: ImagingCommentScope
    series_uid: str | None = Field(default=None, max_length=64)
    from_index: int | None = Field(default=None, ge=0)
    to_index: int | None = Field(default=None, ge=0)
    sop_uid: str | None = Field(default=None, max_length=64)
    frame: int | None = Field(default=None, ge=0)
    shape: ImagingShape | None = None
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    kind: ImagingCommentKind = "user"
    ai_model: str | None = Field(default=None, max_length=MAX_AI_MODEL)
    level: ImagingCommentLevel = "info"
    tags: list[str] = Field(default_factory=list)
    text: str = Field(default="", max_length=MAX_TEXT)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("title", mode="before")
    @classmethod
    def _normalize_title(cls, value: object) -> object:
        return normalize_title(value)

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)


class ImagingExportChecklistItem(ApiModel):
    id: str = Field(min_length=1, max_length=64)
    position: int = 0
    question: str = Field(min_length=1, max_length=500)
    hint: str = Field(default="", max_length=4000)
    answer: ImagingChecklistAnswer = "open"
    note: str = Field(default="", max_length=MAX_TEXT)
    answered_at: datetime | None = None
    updated_at: datetime | None = None


class ImagingExportProgress(ApiModel):
    series_uid: str = Field(max_length=64)
    viewed: list[tuple[int, int]] = Field(default_factory=list, max_length=5000)
    first_viewed_at: datetime | None = None
    last_viewed_at: datetime | None = None
    completed_at: datetime | None = None


class ImagingExportSummary(ApiModel):
    text: str = Field(default="", max_length=MAX_TEXT)
    updated_at: datetime | None = None


class ImagingReviewExport(ApiModel):
    """JSON backup of a study's review data ("Notizenspeicher"). Series and slices are referenced by DICOM UIDs,
    so a backup also fits the same study imported in another installation."""

    format: Literal["gesundheitsakte.imaging-review"] = REVIEW_FORMAT
    version: int = Field(default=REVIEW_VERSION, ge=1, le=REVIEW_VERSION)
    exported_at: datetime | None = None
    study: ImagingExportStudy
    series: list[ImagingExportSeries] = Field(default_factory=list, max_length=2000)
    marks: list[ImagingExportMark] = Field(default_factory=list, max_length=20000)
    comments: list[ImagingExportComment] = Field(default_factory=list, max_length=20000)
    checklist: list[ImagingExportChecklistItem] = Field(default_factory=list, max_length=MAX_QUESTIONS)
    progress: list[ImagingExportProgress] = Field(default_factory=list, max_length=2000)
    summary: ImagingExportSummary | None = None


class ImagingImportCount(ApiModel):
    added: int = 0
    updated: int = 0
    unchanged: int = 0


class ImagingReviewImportResult(ApiModel):
    marks: ImagingImportCount
    comments: ImagingImportCount
    checklist: ImagingImportCount
    progress: ImagingImportCount
    summary: ImagingImportCount
    skipped: int  # entries whose series is not part of this study
    review: ImagingReviewRead
