"""Tables of the module. Conventions: table names ``<module>_<thing>`` (singular), ``IdMixin`` (String(32)
uuid hex), ``PersonOwnedMixin`` for person data (cascade delete, bumps ``person.data_version``),
``TimestampMixin`` (UTC). No Alembic revisions during the parallel phase."""

from __future__ import annotations

from datetime import date

from sqlalchemy import Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class TemplateEntry(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "template_entry"

    title: Mapped[str] = mapped_column(String(200))
    entry_date: Mapped[date] = mapped_column(index=True)
    value: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None]  # used by the reminder provider example
