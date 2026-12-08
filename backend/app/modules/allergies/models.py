"""Tables of the allergies module (Allergien und Unverträglichkeiten), as recorded - never inferred."""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

ALLERGY_CATEGORIES = ("medication", "food", "environment", "other")  # Medikament | Lebensmittel | Umwelt | Sonstiges
ALLERGY_VERIFICATIONS = ("self_observed", "physician_confirmed", "allergy_pass")
ALLERGY_STATUSES = ("active", "inactive")


class Allergy(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """An allergy or intolerance. Source documents are core links (``allergy --source--> document``)."""

    __tablename__ = "allergies_allergy"

    substance: Mapped[str] = mapped_column(String(200))  # as recorded
    category: Mapped[str] = mapped_column(String(16), default="other", index=True)
    reaction: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(String(80))  # free text as recorded (no own scale)
    verification: Mapped[str] = mapped_column(String(24), default="self_observed")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    since: Mapped[str | None] = mapped_column(String(10))  # partial date YYYY[-MM[-DD]]
    recorded_on: Mapped[date | None]
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    provider_text: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16), default="manual")  # manual | capture
