"""API models of the imaging module (camelCase JSON via ``ApiModel``)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.schemas import ApiModel

Orientation = Literal["axial", "sagittal", "coronal", "mixed", ""]
VoiFunction = Literal["LINEAR", "LINEAR_EXACT", "SIGMOID"]


class WindowPreset(ApiModel):
    center: float
    width: float
    function: str = "LINEAR"
    explanation: str = ""


class ImagingSeriesRead(ApiModel):
    id: str
    study_id: str
    person_id: str
    series_uid: str
    series_number: int | None
    description: str
    label: str  # description or "Serie <n>"
    modality: str
    body_part: str | None
    orientation: str
    frame_count: int
    instance_count: int
    rows: int | None
    columns: int | None
    pixel_spacing: list[float] | None
    slice_thickness: float | None
    window_center: float | None
    window_width: float | None
    voi_function: str | None
    windows: list[WindowPreset]
    photometric: str | None
    color: bool  # true-color series (RGB, YBR_*, PALETTE COLOR): frames via /frames/{index}/image, no windowing
    transfer_syntax: str | None
    compressed: bool
    sort_mode: str
    thumbnail_url: str
    created_at: datetime


class StudyRead(ApiModel):
    id: str
    person_id: str
    study_uid: str
    study_date: date | None
    study_time: str | None
    description: str
    title: str | None
    label: str  # title or description or modality fallback
    modalities: list[str]
    accession_number: str | None
    institution: str | None
    series_count: int
    instance_count: int
    frame_count: int
    presentation_states: int
    size_bytes: int
    storage_path: str  # folder of the originals, relative to DATA_DIR (POSIX)
    report_count: int = 0
    thumbnail_url: str | None = None
    created_at: datetime
    updated_at: datetime


class StudyDetail(StudyRead):
    series: list[ImagingSeriesRead] = Field(default_factory=list)


class StudyUpdate(ApiModel):
    title: str | None = Field(default=None, max_length=200)


class InfoTag(ApiModel):
    tag: str  # "(0008,0060)"
    keyword: str
    value: str


class SeriesInfo(ApiModel):
    series: ImagingSeriesRead
    index: int
    instance_number: int | None
    sop_uid: str
    frame: int
    tags: list[InfoTag]


class StudyLinkRead(ApiModel):
    link_id: str
    relation: str
    direction: Literal["out", "in"]
    type: str
    id: str
    label: str
    url: str | None
    available: bool  # False if the linked module/entity is not present (e.g. procedures module absent)


class StudyLinkCreate(ApiModel):
    to_type: str = Field(min_length=1, max_length=64)
    to_id: str = Field(min_length=1, max_length=128)
    relation: str = Field(default="report", pattern=r"^[a-z][a-z0-9_]{0,63}$")


# --- import ---------------------------------------------------------------------------------------
class UploadSessionCreate(ApiModel):
    person_id: str


class UploadSessionRead(ApiModel):
    id: str
    person_id: str
    file_count: int
    size_bytes: int
    max_request_bytes: int  # client splits files/batches below this size


class UploadFilesResult(ApiModel):
    file_count: int
    size_bytes: int
    received: int  # files (or chunk bytes) accepted by this request


class ImportStarted(ApiModel):
    job_id: str
    upload_id: str


class ImportProgress(ApiModel):
    """Shape of ``job.result`` for jobs of type ``imaging.import`` (polled via ``GET /api/v1/jobs/{id}``)."""

    phase: Literal["queued", "scan", "import", "index", "done"]
    total: int = 0
    processed: int = 0
    new_instances: int = 0
    duplicates: int = 0
    skipped: int = 0
    errors: int = 0
    presentation_states: int = 0
    study_ids: list[str] = Field(default_factory=list)


# --- AI source basket -----------------------------------------------------------------------------
class ImagingAiFrameRef(ApiModel):
    series_id: str
    index: int = Field(ge=0)
    center: float | None = None
    width: float | None = Field(default=None, gt=0)


class ImagingAiPreviewRequest(ApiModel):
    person_id: str
    study_id: str
    frames: list[ImagingAiFrameRef] = Field(min_length=1, max_length=6)
    question: str = Field(min_length=1, max_length=4000)
    include_notes: bool = True
    points: bool = False  # "KI setzt Bildpunkte": structured answer with up to 8 image points (JSON schema)


class ImagingAiAskRequest(ApiModel):
    """Confirmation of a shared egress preview (``AiPreviewRead.id`` + ``sha256``) created by ``/ai/preview``."""

    preview_id: str
    sha256: str = Field(min_length=64, max_length=64)


class ImagingAiPoint(ApiModel):
    """An image point set by the AI (``points: true``), mapped back to the slice it was sent as. Save it as a comment
    of kind ``ai`` (scope ``slice``, ``fromIndex = index``, point shape ``x``/``y``, ``title``, ``text``, ``sopUid``
    + ``frame``, ``aiModel`` of the answer and ``signature`` as ``aiSignature``)."""

    series_id: str
    index: int  # stack position (0-based)
    sop_uid: str | None  # SOP Instance UID of the slice (anchor for the shape)
    frame: int | None  # frame within a multi-frame instance
    x: float  # 0..1 of the image width, from the left
    y: float  # 0..1 of the image height, from the top
    title: str  # 1-3 neutral words naming the visible structure
    text: str  # at most two sentences, guarded like the answer
    signature: str  # lets the user save exactly this point as a comment of kind "ai"


class ImagingAiAnswer(ApiModel):
    text: str
    model: str
    provider: str
    replaced: bool  # True if the guard replaced the model output with the fixed sentence
    study_id: str
    ai_model: str  # "<provider> · <model>": store as ``aiModel`` when saving the answer as a comment of kind "ai"
    signature: str  # lets the user save exactly this answer as a comment of kind "ai"
    points: list[ImagingAiPoint] = Field(default_factory=list)  # only with ``points: true`` in the preview
    warning: str | None = None
