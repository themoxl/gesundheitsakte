"""Export of Thea conversations and cards (person scoped via ``subject_person_id``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.export.contract import model_rows
from app.core.thea.models import TheaCard, TheaMessage, TheaThread


class TheaExport:
    module = "thea"

    def export_for_user(self, session: Session, person_id: str, user_id: str) -> dict[str, list[dict[str, Any]]]:
        return self.export(session, person_id, user_id=user_id)

    def export(
        self, session: Session, person_id: str | None, *, user_id: str | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        threads = model_rows(session, TheaThread, person_id, person_attr="subject_person_id", user_id=user_id)
        thread_ids = [t["id"] for t in threads]
        messages: list[dict[str, Any]] = []
        if thread_ids:
            columns = [c.key for c in TheaMessage.__table__.columns]
            for row in session.scalars(select(TheaMessage).where(TheaMessage.thread_id.in_(thread_ids))):
                values = {k: getattr(row, k) for k in columns}
                messages.append({k: v.isoformat() if isinstance(v, datetime) else v for k, v in values.items()})
        return {
            "thea_thread": threads,
            "thea_message": messages,
            "thea_card": model_rows(session, TheaCard, person_id, person_attr="subject_person_id", user_id=user_id),
        }
