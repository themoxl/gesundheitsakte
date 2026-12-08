from datetime import date
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class EcgExam(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "ecg_exam"

    performed_on: Mapped[date] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(200))
    recorded_by: Mapped[str | None] = mapped_column(String(200))
    duration_minutes: Mapped[float | None]
    heart_rate_bpm: Mapped[float | None]
    pr_ms: Mapped[float | None]
    qrs_ms: Mapped[float | None]
    qt_ms: Mapped[float | None]
    qtc_ms: Mapped[float | None]
    qtc_method: Mapped[str | None] = mapped_column(String(100))
    axis_deg: Mapped[float | None]
    rhythm_text: Mapped[str | None] = mapped_column(String(300))
    findings: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)

    # Keep the original text, not an interpolated or reconstructed trace. The archive/list
    # and its providers never load the potentially large CSV column. Its samples also live in an ``EcgTrace``
    # (source "csv") so every curve - imported, reconstructed or from a device - is handled the same way.
    waveform_csv: Mapped[str | None] = mapped_column(Text, deferred=True)
    waveform_filename: Mapped[str | None] = mapped_column(String(300))
    waveform_sample_count: Mapped[int] = mapped_column(default=0)


class EcgTrace(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One curve of an exam with one or more leads, as first-class data with its provenance.

    ``source``: ``csv`` (explicit interchange CSV, original kept on the exam), ``digitized`` (reconstructed from a
    scan/photo - never original data), ``pdf_vector`` (paths of a device-generated PDF) or ``smartwatch``
    (device export, e.g. Apple Health). ``data`` holds the samples (deferred): ``{"fs", "t0Ms", "leads": {name:
    [mV | null]}}`` for uniform rates, plus ``"timeMs"`` for irregular CSV timestamps. Provenance: document +
    page + crop (fractions of the page), ``params`` (paper speed, gain, grid, calibration, warnings ...),
    ``algorithm``, ``quality`` (0..1), ``created_by``. ``analysis`` caches the signal analysis per lead (versioned);
    ``analysis_summary`` is its small summary for lists, search and Thea.
    """

    __tablename__ = "ecg_trace"

    exam_id: Mapped[str] = mapped_column(String(32), ForeignKey("ecg_exam.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(200), default="")
    leads: Mapped[list[str]] = mapped_column(JSON, default=list)
    sample_rate_hz: Mapped[float | None]
    sample_count: Mapped[int] = mapped_column(default=0)
    duration_ms: Mapped[float] = mapped_column(default=0.0)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, deferred=True)
    document_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("document.id", ondelete="SET NULL"), index=True
    )
    page_no: Mapped[int | None]
    crop: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    algorithm: Mapped[str | None] = mapped_column(String(64))
    quality: Mapped[float | None]
    source_meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, deferred=True)
    analysis_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class EcgComment(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A personal comment (or a saved AI answer, ``kind = "ai"``) on an exam.

    ``target``: ``exam`` (whole exam), ``page`` (a page of a linked report: ``document_id`` + ``page_no``, optional
    ``shape`` point/rectangle in page fractions) or ``trace`` (``trace_id``, optional ``lead`` and time point/range
    ``from_ms``..``to_ms``). Deleting the exam or the trace deletes its comments.
    """

    __tablename__ = "ecg_comment"

    exam_id: Mapped[str] = mapped_column(String(32), ForeignKey("ecg_exam.id", ondelete="CASCADE"), index=True)
    target: Mapped[str] = mapped_column(String(8), default="exam")
    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    page_no: Mapped[int | None]
    shape: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    trace_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("ecg_trace.id", ondelete="CASCADE"), index=True)
    lead: Mapped[str | None] = mapped_column(String(16))
    from_ms: Mapped[float | None]
    to_ms: Mapped[float | None]
    kind: Mapped[str] = mapped_column(String(8), default="user")
    level: Mapped[str] = mapped_column(String(16), default="info")
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
