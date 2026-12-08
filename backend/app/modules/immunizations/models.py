"""Tables of the immunizations module (Impfbuch entries)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class Immunization(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One vaccination as written in the Impfbuch. ``targets`` = disease ids from the catalog (from the
    matched product or chosen by hand). Source documents are core links (``immunization --source--> document``)."""

    __tablename__ = "immunizations_immunization"

    administered_on: Mapped[date] = mapped_column(index=True)
    vaccine_name: Mapped[str] = mapped_column(String(200))  # trade name as recorded
    product_id: Mapped[str | None] = mapped_column(String(64))  # catalog product id (matched)
    targets: Mapped[list[str]] = mapped_column(JSON, default=list)
    batch: Mapped[str | None] = mapped_column(String(80))  # Ch.-B.
    dose_number: Mapped[int | None]
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    provider_text: Mapped[str | None] = mapped_column(String(200))  # doctor/stamp as recorded
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16), default="manual")  # manual | capture
