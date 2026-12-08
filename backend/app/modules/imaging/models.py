"""Index tables of the imaging module. Originals stay unchanged (read-only) under
``DATA_DIR/library/<person-slug>/imaging/<date>_<modality>-<region>_<id>/…`` (``ImagingStudy.storage_path``,
see :mod:`app.modules.imaging.storage`); these tables only index them.

Dedupe key: ``(person_id, sop_uid)`` - the same DICOM object is imported once per person.

Review data of a study (marked slices, comments with scope, checklist, viewing progress, own summary) lives in
the ``imaging_mark`` … ``imaging_review`` tables below. All of it hangs on the study (``ON DELETE CASCADE``), so
deleting a study removes its review data; checklist templates belong to the person.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Float, ForeignKey, Index, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class ImagingStudy(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "imaging_study"
    __table_args__ = (UniqueConstraint("person_id", "study_uid"),)

    study_uid: Mapped[str] = mapped_column(String(64))
    study_date: Mapped[date | None] = mapped_column(index=True)
    study_time: Mapped[str | None] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(String(200), default="")  # DICOM StudyDescription
    title: Mapped[str | None] = mapped_column(String(200))  # optional label set by the user
    modalities: Mapped[list[str]] = mapped_column(JSON, default=list)
    accession_number: Mapped[str | None] = mapped_column(String(32))
    institution: Mapped[str | None] = mapped_column(String(200))
    storage_path: Mapped[str] = mapped_column(String(400))  # relative to DATA_DIR (POSIX)
    series_count: Mapped[int] = mapped_column(default=0)
    instance_count: Mapped[int] = mapped_column(default=0)
    frame_count: Mapped[int] = mapped_column(default=0)
    presentation_states: Mapped[int] = mapped_column(default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)

    series: Mapped[list[ImagingSeries]] = relationship(
        back_populates="study", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )


class ImagingSeries(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "imaging_series"
    __table_args__ = (UniqueConstraint("study_id", "series_uid"),)

    study_id: Mapped[str] = mapped_column(String(32), ForeignKey("imaging_study.id", ondelete="CASCADE"), index=True)
    series_uid: Mapped[str] = mapped_column(String(64))
    series_number: Mapped[int | None]
    description: Mapped[str] = mapped_column(String(200), default="")
    modality: Mapped[str] = mapped_column(String(16), default="")
    body_part: Mapped[str | None] = mapped_column(String(64))
    orientation: Mapped[str] = mapped_column(String(16), default="")  # axial | sagittal | coronal | mixed | ""
    is_image: Mapped[bool] = mapped_column(default=True)  # False for presentation-state series (PR)
    frame_count: Mapped[int] = mapped_column(default=0)
    instance_count: Mapped[int] = mapped_column(default=0)
    rows: Mapped[int | None]
    columns: Mapped[int | None]
    pixel_spacing: Mapped[list[float] | None] = mapped_column(JSON)
    slice_thickness: Mapped[float | None] = mapped_column(Float)
    window_center: Mapped[float | None] = mapped_column(Float)
    window_width: Mapped[float | None] = mapped_column(Float)
    voi_function: Mapped[str | None] = mapped_column(String(16))
    windows: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    photometric: Mapped[str | None] = mapped_column(String(16))
    # any instance is a color image (RGB, YBR_*, PALETTE COLOR): shown in true color, without windowing
    color: Mapped[bool] = mapped_column(default=False, server_default=false())
    transfer_syntax: Mapped[str | None] = mapped_column(String(120))
    compressed: Mapped[bool] = mapped_column(default=False)
    sort_mode: Mapped[str] = mapped_column(String(16), default="instance")  # instance | position | file

    study: Mapped[ImagingStudy] = relationship(back_populates="series")
    instances: Mapped[list[ImagingInstance]] = relationship(
        back_populates="series", cascade="all, delete-orphan", passive_deletes=True
    )


class ImagingInstance(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "imaging_instance"
    __table_args__ = (
        UniqueConstraint("person_id", "sop_uid"),
        Index("ix_imaging_instance_series_offset", "series_id", "frame_offset"),
    )

    series_id: Mapped[str] = mapped_column(String(32), ForeignKey("imaging_series.id", ondelete="CASCADE"))
    sop_uid: Mapped[str] = mapped_column(String(64))
    sop_class_uid: Mapped[str | None] = mapped_column(String(64))
    instance_number: Mapped[int | None]
    frame_count: Mapped[int] = mapped_column(default=1)
    frame_offset: Mapped[int] = mapped_column(default=0)  # index of the first frame within the series stack
    file_path: Mapped[str] = mapped_column(String(400))  # relative to DATA_DIR (POSIX), read-only original
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    rows: Mapped[int | None]
    columns: Mapped[int | None]
    color: Mapped[bool] = mapped_column(default=False, server_default=false())  # RGB / YBR_* / PALETTE COLOR
    position: Mapped[list[float] | None] = mapped_column(JSON)  # ImagePositionPatient
    orientation: Mapped[list[float] | None] = mapped_column(JSON)  # ImageOrientationPatient
    distance: Mapped[float | None] = mapped_column(Float)  # position along the slice normal
    plane: Mapped[str] = mapped_column(String(16), default="")
    pixel_spacing: Mapped[list[float] | None] = mapped_column(JSON)
    window_center: Mapped[float | None] = mapped_column(Float)
    window_width: Mapped[float | None] = mapped_column(Float)
    voi_function: Mapped[str | None] = mapped_column(String(16))
    rescale_slope: Mapped[float | None] = mapped_column(Float)
    rescale_intercept: Mapped[float | None] = mapped_column(Float)
    transfer_syntax: Mapped[str | None] = mapped_column(String(120))
    # windows from presentation states: {"*" | "<frame>": [center, width, function]}; later PRs win
    presentation_windows: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # presentation-state objects keep their parsed references here (series.is_image == False):
    # {"created": "<date><time>", "refs": [{"sop", "frame", "center", "width", "fn"}, ...]}
    presentation_refs: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    series: Mapped[ImagingSeries] = relationship(back_populates="instances")


# --- review data ------------------------------------------------------------------------------------
COMMENT_SCOPES = ("slice", "range", "series", "study")
COMMENT_LEVELS = ("info", "interesting", "flagged", "question")  # Notiz · Interessant · Auffällig · Frage an Arzt
COMMENT_KINDS = ("user", "ai")  # own comment · saved AI answer (text locked)
CHECKLIST_ANSWERS = ("open", "yes", "no", "unclear")


def _study_fk() -> Mapped[str]:
    return mapped_column(String(32), ForeignKey("imaging_study.id", ondelete="CASCADE"), index=True)


class ImagingMark(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A marked slice ("Markierte Bilder"): one per series and stack position."""

    __tablename__ = "imaging_mark"
    __table_args__ = (UniqueConstraint("series_id", "frame_index"),)

    study_id: Mapped[str] = _study_fk()
    series_id: Mapped[str] = mapped_column(String(32), ForeignKey("imaging_series.id", ondelete="CASCADE"))
    frame_index: Mapped[int]  # stack position (0-based, as in /frames/{index})
    sop_uid: Mapped[str | None] = mapped_column(String(64))  # anchor for exports (stable across installations)
    frame: Mapped[int] = mapped_column(default=0)  # frame within a multi-frame instance
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class ImagingComment(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A personal comment (or a saved AI answer, ``kind = "ai"``) on a slice, a slice range, a whole series or the
    whole study.

    ``scope``: ``slice`` (``from_index`` = ``to_index``), ``range`` (``from_index`` ≤ ``to_index``), ``series``
    (no indices) or ``study`` (no series). ``shape`` is an optional point or rectangle, normalised to 0..1
    (``{"kind": "point", "x", "y"}`` / ``{"kind": "rect", "x", "y", "w", "h"}``), drawn on the slice given by
    ``sop_uid`` + ``frame`` (else on ``from_index``). ``title`` is an optional short heading of the area
    ("Halsgefäße", "Seitenventrikel"; the "Bereich" of DICOM-Viewer's image points).

    ``kind = "ai"``: the text is exactly what the answer guard let through in ``/imaging/ai/ask`` (saved only with
    the server's signature, never editable); ``ai_model`` names provider and model ("Claude · claude-…")."""

    __tablename__ = "imaging_comment"

    study_id: Mapped[str] = _study_fk()
    series_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("imaging_series.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[str] = mapped_column(String(16), default="slice")
    from_index: Mapped[int | None]
    to_index: Mapped[int | None]
    sop_uid: Mapped[str | None] = mapped_column(String(64))  # SOP Instance UID of the slice the shape is drawn on
    frame: Mapped[int | None]
    shape: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    title: Mapped[str | None] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(8), default="user", server_default="user")  # user | ai
    ai_model: Mapped[str | None] = mapped_column(String(160))  # provider · model of a saved AI answer
    level: Mapped[str] = mapped_column(String(16), default="info")
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    text: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))


class ImagingChecklistItem(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One question of the study's review checklist with its answer (offen / ja / nein / unklar + free text)."""

    __tablename__ = "imaging_checklist_item"

    study_id: Mapped[str] = _study_fk()
    position: Mapped[int] = mapped_column(default=0)
    question: Mapped[str] = mapped_column(String(500))
    hint: Mapped[str] = mapped_column(Text, default="")
    answer: Mapped[str] = mapped_column(String(16), default="open")
    note: Mapped[str] = mapped_column(Text, default="")
    answered_at: Mapped[datetime | None]


class ImagingChecklistTemplate(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A saved question list (``questions`` = ``[{"question", "hint"}]``); the neutral default is built in."""

    __tablename__ = "imaging_checklist_template"

    name: Mapped[str] = mapped_column(String(200))
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class ImagingSeriesProgress(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """Viewed stack positions of a series (merged closed ranges), recorded while the user scrolls."""

    __tablename__ = "imaging_series_progress"
    __table_args__ = (UniqueConstraint("series_id"),)
    __data_version__ = False  # viewing progress is bookkeeping: scrolling must not invalidate Thea's caches

    study_id: Mapped[str] = _study_fk()
    series_id: Mapped[str] = mapped_column(String(32), ForeignKey("imaging_series.id", ondelete="CASCADE"))
    viewed: Mapped[list[list[int]]] = mapped_column(JSON, default=list)  # [[0, 4], [9, 9]]
    viewed_count: Mapped[int] = mapped_column(default=0)
    first_viewed_at: Mapped[datetime | None]
    last_viewed_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]  # first time every slice was seen


class ImagingReview(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """Per-study review header: the user's own written summary and the time of the last JSON backup."""

    __tablename__ = "imaging_review"
    __table_args__ = (UniqueConstraint("study_id"),)

    study_id: Mapped[str] = mapped_column(String(32), ForeignKey("imaging_study.id", ondelete="CASCADE"))
    summary: Mapped[str] = mapped_column(Text, default="")
    summary_updated_at: Mapped[datetime | None]
    exported_at: Mapped[datetime | None]
    imported_at: Mapped[datetime | None]
