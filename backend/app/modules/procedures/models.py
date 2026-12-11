"""Tables of the procedures module (Untersuchungen und Befunde).

Report documents and imaging studies are core links: ``procedure --report--> document`` and
``procedure --imaging_study--> imaging_study`` (entity type registered by the imaging module).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

PROCEDURE_KINDS = ("mri", "ct", "xray", "ultrasound", "endoscopy", "surgery", "function_test", "other")


class Procedure(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "procedures_procedure"

    kind: Mapped[str] = mapped_column(String(16), default="other", index=True)
    title: Mapped[str] = mapped_column(String(300))  # as recorded, e.g. "MRT Schädel nativ"
    body_region: Mapped[str | None] = mapped_column(String(200))
    performed_on: Mapped[date] = mapped_column(index=True)
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    provider_text: Mapped[str | None] = mapped_column(String(200))
    indication: Mapped[str | None] = mapped_column(Text)  # Fragestellung, as printed
    findings_summary: Mapped[str | None] = mapped_column(Text)  # verbatim "Beurteilung" from the report
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16), default="manual")  # manual | capture
    hearing_measurements: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), deferred=True)
