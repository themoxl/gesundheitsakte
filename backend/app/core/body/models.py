from __future__ import annotations

from typing import Any

from sqlalchemy import String, UniqueConstraint, delete, event
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin
from app.plugins import Registry


class BodyOverride(IdMixin, PersonOwnedMixin, Base):
    """One explicit replacement per entry. An empty list suppresses automatic assignments."""

    __tablename__ = "body_override"
    __table_args__ = (UniqueConstraint("person_id", "ref_type", "ref_id"),)
    __data_version__ = False  # navigation metadata, outside the clinical record versions

    ref_type: Mapped[str] = mapped_column(String(64))
    ref_id: Mapped[str] = mapped_column(String(128))
    assignments: Mapped[list[dict[str, Any]]]


@event.listens_for(Session, "after_flush")
def _delete_entry_overrides(session: Session, _flush_context: Any) -> None:
    """Remove manual metadata when its registered record is deleted."""
    registry = session.info.get("registry")
    if not session.deleted or not isinstance(registry, Registry):
        return
    by_model = {
        entry.model: entry
        for entry in registry.entity_types.values()
        if entry.model is not None and entry.person_attr is not None
    }
    for row in session.deleted:
        entry = by_model.get(type(row))
        if entry is not None and entry.person_attr is not None:
            session.connection().execute(
                delete(BodyOverride).where(
                    BodyOverride.person_id == getattr(row, entry.person_attr),
                    BodyOverride.ref_type == entry.name,
                    BodyOverride.ref_id == row.id,
                )
            )
