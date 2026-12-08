from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin

PROVIDER_KINDS = ("praxis", "klinik", "labor", "radiologie", "apotheke", "sonstige")


class Provider(IdMixin, TimestampMixin, Base):
    """Doctor's office, clinic, lab, radiology, pharmacy ... shared by the whole family (not person-owned)."""

    __tablename__ = "provider"

    name: Mapped[str] = mapped_column(String(200), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="praxis")
    specialty: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(64))
    email: Mapped[str | None] = mapped_column(String(200))
    website: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
