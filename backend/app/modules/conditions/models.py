"""Tables of the conditions module (Diagnosen) and the locally imported ICD-10-GM classification.

The ICD-10-GM data itself is never shipped (catalog/icd10gm/README.md); ``app import-icd10gm <path>``
fills ``conditions_icd10gm_code`` from the official BfArM files.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin, utcnow

CONDITION_STATUSES = ("active", "resolved", "suspected", "excluded")  # aktiv | abgeklungen | Verdacht | Ausschluss


class Condition(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """A diagnosis as recorded by a physician (never inferred). Source documents are core links
    (``condition --source--> document``)."""

    __tablename__ = "conditions_condition"

    display_text: Mapped[str] = mapped_column(String(300))  # wording as printed
    icd10_code: Mapped[str | None] = mapped_column(String(32), index=True)  # as printed, e.g. "J45.0 G"
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    status_changed_at: Mapped[datetime] = mapped_column(default=utcnow)
    onset: Mapped[str | None] = mapped_column(String(10))  # partial date YYYY[-MM[-DD]]
    resolved: Mapped[str | None] = mapped_column(String(10))
    recorded_on: Mapped[date | None]  # date of the letter/report stating it
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    provider_text: Mapped[str | None] = mapped_column(String(200))  # provider as printed (if not in the list)
    note: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(String(16), default="manual")  # manual | capture


class Icd10gmCode(Base):
    """One ICD-10-GM category from the official BfArM files (unchanged wording, source notice required)."""

    __tablename__ = "conditions_icd10gm_code"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)  # "J45.0"
    code_compact: Mapped[str] = mapped_column(String(16), index=True)  # "J450"
    title: Mapped[str] = mapped_column(String(500))
    title_search: Mapped[str] = mapped_column(String(500))  # casefolded (SQLite LIKE is ASCII-only)
    terminal: Mapped[bool | None]
    version: Mapped[str] = mapped_column(String(32), default="")


class Icd10gmImport(IdMixin, Base):
    __tablename__ = "conditions_icd10gm_import"

    version: Mapped[str] = mapped_column(String(32), default="")
    source_format: Mapped[str] = mapped_column(String(16))  # claml | text
    filename: Mapped[str] = mapped_column(String(300), default="")  # base name only
    count: Mapped[int] = mapped_column(default=0)
    imported_at: Mapped[datetime] = mapped_column(default=utcnow)
