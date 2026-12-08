"""Tables of the checkups module (``create_all``, no Alembic revision during the parallel phase)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

PRECISIONS = ("day", "month", "year")


class CheckupEntry(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A checkup that was done. ``rule_id`` = catalog rule (``None`` = other, then ``title`` is required).

    ``done_on`` is the first day of the period when only month/year are known (``precision``).
    """

    __tablename__ = "checkups_entry"

    rule_id: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str | None] = mapped_column(String(200))
    done_on: Mapped[date] = mapped_column(index=True)
    precision: Mapped[str] = mapped_column(String(8), default="day")
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    provider_name: Mapped[str | None] = mapped_column(String(200))
    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
