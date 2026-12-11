"""Documents contract: kinds, text model and the text-source strategy hook.

Text extraction runs as job ``documents.process``. It tries every registered :class:`TextSource` in
ascending ``priority`` and keeps the first result that is *sufficient* (on average at least
``MIN_CHARS_PER_PAGE`` non-space characters per page). Core ships ``text_layer`` (pdfplumber, priority 10).
Other plugins add sources without touching the documents code::

    plugin = Plugin(name="ai", text_sources=[VisionTextSource()])    # e.g. priority 80
    plugin = Plugin(name="ocr", text_sources=[OcrMyPdfTextSource()])  # e.g. priority 50

Word boxes are normalised to the page: ``x0, y0, x1, y1`` in ``0..1`` with the origin top-left, so the
frontend can position ``.src-mark`` overlays as percentages at any zoom level.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import Field

from app.schemas import ApiModel

DocumentKind = Literal[
    "lab_report",
    "letter",
    "examination_report",
    "imaging_report",
    "vaccination_record",
    "prescription",
    "medication_plan",
    "allergy_pass",
    "sick_note",
    "invoice",
    "photo",
    "other",
]
DOCUMENT_KINDS: tuple[str, ...] = DocumentKind.__args__  # type: ignore[attr-defined]
# Upload/inbox choice "auto": stored as "other", the processing job sets the kind from the text (classify.guess_kind)
KIND_AUTO = "auto"
UploadKind = DocumentKind | Literal["auto"]

# German file-name label per kind (library/<person>/<year>/<date>_<label>_<slug>_<id>.<ext>)
KIND_FILE_LABEL: dict[str, str] = {
    "lab_report": "labor",
    "letter": "arztbrief",
    "examination_report": "untersuchungsbefund",
    "imaging_report": "bildgebung",
    "vaccination_record": "impfpass",
    "prescription": "rezept",
    "medication_plan": "medikationsplan",
    "allergy_pass": "allergiepass",
    "sick_note": "au",
    "invoice": "rechnung",
    "photo": "foto",
    "other": "dokument",
}

DocumentStatus = Literal["pending", "processing", "ready", "error"]
TextSourceName = str  # "text_layer" | "ocr" | "vision" | "none" | custom
MIN_CHARS_PER_PAGE = 25


class Word(ApiModel):
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


class PageText(ApiModel):
    page_no: int  # 1-based
    text: str = ""
    words: list[Word] = Field(default_factory=list)
    width: float | None = None  # page size in PDF points (if known)
    height: float | None = None


class DocumentText(ApiModel):
    """Result of :func:`app.core.documents.service.get_document_text`."""

    document_id: str
    text_source: TextSourceName
    page_count: int
    pages: list[PageText]

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)


@dataclass
class TextSourceInput:
    document_id: str
    person_id: str
    mime: str
    path: Path  # absolute path of the original (read-only!)
    page_count: int
    render_page: Callable[[int, int], Path]  # (page_no, dpi) -> PNG path (cached in derived/)


@dataclass
class TextExtraction:
    source: TextSourceName
    pages: list[PageText] = field(default_factory=list)
    model: str | None = None  # e.g. vision model name

    def char_count(self) -> int:
        return sum(len("".join(p.text.split())) for p in self.pages)

    def is_sufficient(self, page_count: int) -> bool:
        return page_count > 0 and self.char_count() / page_count >= MIN_CHARS_PER_PAGE


@runtime_checkable
class TextSource(Protocol):
    name: TextSourceName
    priority: int  # lower runs first: text_layer 10, ocr 50, vision 80

    def supports(self, doc: TextSourceInput) -> bool: ...

    def extract(self, doc: TextSourceInput) -> TextExtraction | None:
        """Return text per page, or ``None`` if not applicable/available. May be slow (runs in the worker)."""
        ...


class TextSourceUnavailable(Exception):
    """Raise from ``extract`` when the source cannot run (binary missing, model offline): try the next one."""
