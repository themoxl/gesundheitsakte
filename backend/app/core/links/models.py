from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, utcnow


class Link(IdMixin, Base):
    """Directed relation between two entities, e.g. condition --source--> document,
    procedure --imaging_study--> imaging study. ``relation`` is a free snake_case verb."""

    __tablename__ = "link"
    __table_args__ = (
        UniqueConstraint("from_type", "from_id", "to_type", "to_id", "relation"),
        Index("ix_link_from", "from_type", "from_id"),
        Index("ix_link_to", "to_type", "to_id"),
    )

    person_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)
    from_type: Mapped[str] = mapped_column(String(64))
    from_id: Mapped[str] = mapped_column(String(128))
    to_type: Mapped[str] = mapped_column(String(64))
    to_id: Mapped[str] = mapped_column(String(128))
    relation: Mapped[str] = mapped_column(String(64), default="related")  # source | related | evidence | ...
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
