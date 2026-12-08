"""Tables of the medications module (``create_all``; no Alembic revision during the parallel phase)."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import JSON, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

MEDICATION_STATUSES = ("active", "paused", "stopped")  # aktiv | pausiert | abgesetzt
MEDICATION_SOURCES = ("manual", "bmp", "plan_photo", "import")


class Medication(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A medication as prescribed/recorded. ``reason`` is stored verbatim as recorded (e.g. from the plan)."""

    __tablename__ = "medications_medication"

    name: Mapped[str] = mapped_column(String(300))
    ingredients: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{name, strength}]
    strength: Mapped[str | None] = mapped_column(String(120))
    form: Mapped[str | None] = mapped_column(String(120))
    form_code: Mapped[str | None] = mapped_column(String(8))  # IFA code from a BMP (``f``)
    pzn: Mapped[str | None] = mapped_column(String(8), index=True)
    atc: Mapped[str | None] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(Text)
    prescriber_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    prescriber_name: Mapped[str | None] = mapped_column(String(200))
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    as_needed: Mapped[bool] = mapped_column(default=False)
    instructions: Mapped[str | None] = mapped_column(Text)  # BMP "Hinweise" (``i``), verbatim
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    bmp_instance: Mapped[str | None] = mapped_column(String(64))
    bmp_section: Mapped[str | None] = mapped_column(String(120))
    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    schedules: Mapped[list[DoseSchedule]] = relationship(
        back_populates="medication",
        cascade="all, delete-orphan",
        order_by="DoseSchedule.valid_from",
        lazy="selectin",
    )

    @property
    def current_schedule(self) -> DoseSchedule | None:
        open_rows = [s for s in self.schedules if s.valid_to is None]
        if open_rows:
            return max(open_rows, key=lambda s: (s.valid_from, s.created_at))
        return max(self.schedules, key=lambda s: (s.valid_from, s.created_at)) if self.schedules else None


class DoseSchedule(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """Dose schedule as prescribed. History: a change closes the previous row (``valid_to``).

    ``kind="structured"``: morgens/mittags/abends/nachts as written ("1", "1/2", "0,5"); ``kind="text"``: free
    text (``text``). ``weekday`` 1-7 (BMP ``wo``) = once a week on that day.
    """

    __tablename__ = "medications_dose_schedule"

    medication_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("medications_medication.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), default="structured")
    morning: Mapped[str | None] = mapped_column(String(16))
    midday: Mapped[str | None] = mapped_column(String(16))
    evening: Mapped[str | None] = mapped_column(String(16))
    night: Mapped[str | None] = mapped_column(String(16))
    text: Mapped[str | None] = mapped_column(String(300))
    unit: Mapped[str | None] = mapped_column(String(60))
    unit_code: Mapped[str | None] = mapped_column(String(4))
    weekday: Mapped[int | None] = mapped_column(Integer)
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]

    medication: Mapped[Medication] = relationship(back_populates="schedules")


class AtcCode(Base):
    """ATC-GM classification imported by ``app import-atc`` (BfArM/WIdO file, never shipped in the repo)."""

    __tablename__ = "medications_atc"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(500), index=True)
    level: Mapped[int] = mapped_column(Integer)
    extra: Mapped[list[str]] = mapped_column(JSON, default=list)  # further columns as in the file (DDD …)
    source_version: Mapped[str | None] = mapped_column(String(40))
