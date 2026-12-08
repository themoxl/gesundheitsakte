"""Tables of the labs module. Lab VALUES live in the core ``observation`` table (category ``laboratory``);
this module only adds the report header. Observations of a report carry ``group_id = labs_report.id``
(plus ``document_id``/``capture_id`` from the core model)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

REPORT_SOURCES = ("manual", "csv", "document", "capture", "demo")


class LabReport(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One lab report (Laborbefund). Cumulative reports have several collection dates; ``collected_at`` is
    the earliest one, the individual dates live on the observations."""

    __tablename__ = "labs_report"
    __table_args__ = (Index("ix_labs_report_person_collected", "person_id", "collected_at"),)

    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    capture_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("capture.id", ondelete="SET NULL"))
    lab_name: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str | None] = mapped_column(String(200))
    collected_at: Mapped[datetime | None]
    reported_at: Mapped[date | None]
    source: Mapped[str] = mapped_column(String(32), default="manual")  # see REPORT_SOURCES
    source_ref: Mapped[str | None] = mapped_column(String(200))  # e.g. "csv:<sha256 prefix>"
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
