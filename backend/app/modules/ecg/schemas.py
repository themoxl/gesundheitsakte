import re
from datetime import date, datetime
from typing import Any, Literal, Self

from pydantic import Field, FiniteFloat, field_validator, model_validator

from app.core.notes.schemas import normalize_tags
from app.schemas import ApiModel, EntityRef

EcgKind = Literal["resting", "stress", "holter", "wearable", "other"]
EcgTraceSource = Literal["csv", "digitized", "pdf_vector", "smartwatch"]
EcgCommentTarget = Literal["exam", "page", "trace"]
EcgCommentLevel = Literal["info", "interesting", "flagged", "question"]
EcgCommentKind = Literal["user", "ai"]
EcgVectorLayout = Literal["parallel", "sequential"]
LEAD_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 ._+\-]{0,15}$"
MAX_TEXT = 20000
MAX_AI_ITEMS = 6
MAX_AI_WINDOW_MS = 12000.0


class EcgWrite(ApiModel):
    performed_on: date
    kind: EcgKind
    title: str = Field(min_length=1, max_length=200)
    recorded_by: str | None = Field(default=None, max_length=200)
    duration_minutes: FiniteFloat | None = Field(default=None, ge=0)
    heart_rate_bpm: FiniteFloat | None = Field(default=None, ge=0)
    pr_ms: FiniteFloat | None = Field(default=None, ge=0)
    qrs_ms: FiniteFloat | None = Field(default=None, ge=0)
    qt_ms: FiniteFloat | None = Field(default=None, ge=0)
    qtc_ms: FiniteFloat | None = Field(default=None, ge=0)
    qtc_method: str | None = Field(default=None, max_length=100)
    axis_deg: FiniteFloat | None = None
    rhythm_text: str | None = Field(default=None, max_length=300)
    findings: str | None = Field(default=None, max_length=30000)
    note: str | None = Field(default=None, max_length=30000)

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value: str) -> str:
        return value.strip() if isinstance(value, str) else value


class EcgCreate(EcgWrite):
    person_id: str


class EcgRead(EcgWrite):
    id: str
    person_id: str
    created_at: datetime
    updated_at: datetime
    reports: list[EntityRef] = Field(default_factory=list)
    waveform_filename: str | None
    waveform_sample_count: int
    trace_count: int = 0
    reconstructed_count: int = 0  # traces reconstructed from scans
    comment_count: int = 0


class EcgTrendRead(ApiModel):
    """Only the documented measurements and dates needed by the longitudinal overview."""

    id: str
    person_id: str
    performed_on: date
    kind: EcgKind
    title: str
    heart_rate_bpm: float | None
    qtc_ms: float | None
    qtc_method: str | None


class EcgReportLink(ApiModel):
    document_id: str


class EcgWaveform(ApiModel):
    time_ms: list[float]
    leads: dict[str, list[float]]


# --- geometry -----------------------------------------------------------------------------------------
class EcgRect(ApiModel):
    """Rectangle as fractions of a page (0..1, origin top left)."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _inside(self) -> Self:
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("the rectangle must lie inside the page")
        return self


class EcgShape(ApiModel):
    """Point or rectangle on a page, fractions 0..1 (origin top left)."""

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
                raise ValueError("the rect must lie inside the page")
        else:
            self.w = self.h = None
        return self


# --- traces --------------------------------------------------------------------------------------------
class EcgAnalysisSummary(ApiModel):
    """Signal analysis of one lead - automatically calculated, no diagnosis, no rating."""

    lead: str
    version: str
    fs: float
    duration_ms: float
    usable_ms: float
    coverage: float
    beats: int
    hr_mean: float | None = None
    hr_min: float | None = None
    hr_max: float | None = None
    rr_mean_ms: float | None = None
    sdnn_ms: float | None = None
    rmssd_ms: float | None = None
    sqi: float | None = None


class EcgLeadAnalysis(EcgAnalysisSummary):
    r_peaks_ms: list[float] = Field(default_factory=list)
    rr_ms: list[float] = Field(default_factory=list)
    rr_at_ms: list[float] = Field(default_factory=list)


class EcgAnalysisRead(ApiModel):
    trace_id: str
    primary: str | None
    leads: list[EcgLeadAnalysis]


class EcgTraceRead(ApiModel):
    id: str
    exam_id: str
    person_id: str
    source: EcgTraceSource
    label: str
    leads: list[str]
    sample_rate_hz: float | None
    sample_count: int
    duration_ms: float
    reconstructed: bool  # True for traces digitized from a scan/photo: never original data, not diagnostic
    document_id: str | None
    page_no: int | None
    crop: EcgRect | None
    params: dict[str, Any]
    algorithm: str | None
    quality: float | None
    source_meta: dict[str, Any]
    analysis_summary: EcgAnalysisSummary | None
    comment_count: int = 0
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class EcgTraceUpdate(ApiModel):
    label: str | None = Field(default=None, max_length=200)
    leads: list[str] | None = Field(default=None, min_length=1, max_length=12)

    @field_validator("leads")
    @classmethod
    def _leads(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _lead_names(value)


class EcgTraceData(ApiModel):
    trace_id: str | None  # None for an unsaved reconstruction preview
    fs: float | None
    time_ms: list[float]
    leads: dict[str, list[float | None]]


def _lead_names(value: list[str]) -> list[str]:
    names = [v.strip() for v in value]
    if any(not re.fullmatch(LEAD_PATTERN, n) for n in names) or len(set(names)) != len(names):
        raise ValueError("lead names: 1-16 letters/digits, unique")
    return names


class EcgDigitizeRequest(ApiModel):
    """Reconstruct a curve from a region of a linked report page (scan, photo or PDF page)."""

    document_id: str
    page_no: int = Field(default=1, ge=1)
    crop: EcgRect
    paper_speed: float = Field(default=25.0, ge=5, le=100)  # mm/s
    gain: float | None = Field(default=None, ge=1, le=40)  # mm/mV; None = calibration pulse, else 10
    bands: int | None = Field(default=None, ge=1, le=12)  # None = detect
    band_ranges: list[tuple[float, float]] | None = Field(default=None, max_length=12)
    leads: list[str] = Field(default_factory=list, max_length=12)
    detect_calibration: bool = True
    px_per_mm: float | None = Field(default=None, gt=1, le=200)  # manual grid size in px of the original image
    label: str = Field(default="", max_length=200)
    save: bool = True

    @field_validator("leads")
    @classmethod
    def _leads(cls, value: list[str]) -> list[str]:
        return _lead_names(value) if value else value


class EcgVectorRequest(ApiModel):
    """Read the vector curves of a device-generated PDF page."""

    document_id: str
    page_no: int = Field(default=1, ge=1)
    crop: EcgRect | None = None
    paper_speed: float = Field(default=25.0, ge=5, le=100)
    gain: float | None = Field(default=None, ge=1, le=40)
    layout: EcgVectorLayout = "parallel"
    leads: list[str] = Field(default_factory=list, max_length=12)
    detect_calibration: bool = True
    label: str = Field(default="", max_length=200)
    save: bool = True

    @field_validator("leads")
    @classmethod
    def _leads(cls, value: list[str]) -> list[str]:
        return _lead_names(value) if value else value


class EcgReconstructionResult(ApiModel):
    """Result of a digitize/vector request: always the curve, plus the stored trace when ``save`` was set."""

    trace: EcgTraceRead | None
    data: EcgTraceData
    source: EcgTraceSource
    quality: float | None
    params: dict[str, Any]
    warnings: list[str]
    analysis: list[EcgAnalysisSummary]


class EcgSourceDocument(ApiModel):
    document_id: str
    label: str
    mime: str
    page_count: int


# --- comments ------------------------------------------------------------------------------------------
class EcgCommentCreate(ApiModel):
    target: EcgCommentTarget = "exam"
    document_id: str | None = None
    page_no: int | None = Field(default=None, ge=1)
    shape: EcgShape | None = None
    trace_id: str | None = None
    lead: str | None = Field(default=None, max_length=16)
    from_ms: FiniteFloat | None = Field(default=None, ge=0)
    to_ms: FiniteFloat | None = Field(default=None, ge=0)
    kind: EcgCommentKind = "user"
    ai_signature: str | None = Field(default=None, max_length=128)  # required for kind "ai" (from /ai/ask)
    level: EcgCommentLevel = "info"
    tags: list[str] = Field(default_factory=list)
    text: str = Field(default="", max_length=MAX_TEXT)

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, value: list[str]) -> list[str]:
        return normalize_tags(value)


class EcgCommentUpdate(ApiModel):
    """Partial update (``exclude_unset``); the anchor target stays, its position may change. The text of a saved
    AI answer cannot be edited (it stays exactly what the guard let through)."""

    shape: EcgShape | None = None
    lead: str | None = Field(default=None, max_length=16)
    from_ms: FiniteFloat | None = Field(default=None, ge=0)
    to_ms: FiniteFloat | None = Field(default=None, ge=0)
    level: EcgCommentLevel | None = None
    tags: list[str] | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT)

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else normalize_tags(value)


class EcgCommentRead(ApiModel):
    id: str
    exam_id: str
    person_id: str
    target: EcgCommentTarget
    document_id: str | None
    page_no: int | None
    shape: EcgShape | None
    trace_id: str | None
    trace_label: str | None
    lead: str | None
    from_ms: float | None
    to_ms: float | None
    kind: EcgCommentKind
    level: EcgCommentLevel
    tags: list[str]
    text: str
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class EcgTagCount(ApiModel):
    tag: str
    count: int


# --- AI selection ("KI-Auswahl") -------------------------------------------------------------------------
class EcgAiItem(ApiModel):
    """A region of an original page (``page``) or a time window of a trace (``trace``, max. 12 s)."""

    kind: Literal["page", "trace"]
    document_id: str | None = None
    page_no: int | None = Field(default=None, ge=1)
    crop: EcgRect | None = None
    trace_id: str | None = None
    lead: str | None = Field(default=None, max_length=16)  # None = all leads of the trace
    from_ms: FiniteFloat | None = Field(default=None, ge=0)
    to_ms: FiniteFloat | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.kind == "page":
            if not self.document_id or self.page_no is None or self.crop is None:
                raise ValueError("a page item needs document, page and crop")
        else:
            if not self.trace_id or self.from_ms is None or self.to_ms is None:
                raise ValueError("a trace item needs trace, from and to")
            if not 0 < self.to_ms - self.from_ms <= MAX_AI_WINDOW_MS:
                raise ValueError("the time window must be longer than 0 and at most 12 seconds")
        return self


class EcgAiPreviewRequest(ApiModel):
    person_id: str
    exam_id: str
    items: list[EcgAiItem] = Field(min_length=1, max_length=MAX_AI_ITEMS)
    question: str = Field(min_length=1, max_length=4000)
    include_measurements: bool = True
    include_analysis: bool = True
    include_comments: bool = True


class EcgAiAskRequest(ApiModel):
    """Confirmation of a shared egress preview (``AiPreviewRead.id`` + ``sha256``) created by ``/ai/preview``."""

    preview_id: str
    sha256: str = Field(min_length=64, max_length=64)


class EcgAiAnswer(ApiModel):
    text: str
    model: str
    provider: str
    replaced: bool  # True if the guard replaced the model output with the fixed sentence
    exam_id: str
    signature: str  # lets the user save exactly this answer as a comment of kind "ai"
    warning: str | None = None
