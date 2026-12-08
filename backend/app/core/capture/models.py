from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

CAPTURE_STATUSES = ("pending", "extracting", "review", "applied", "discarded", "error")


class Capture(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """An extraction result before it is applied to module tables (plan.md §6/§7)."""

    __tablename__ = "capture"

    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    module: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(80))  # CaptureSchema.kind
    schema_version: Mapped[int] = mapped_column(default=1)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    checks_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    method: Mapped[str] = mapped_column(String(32), default="manual")  # manual | parser | barcode | llm | vision
    model: Mapped[str | None] = mapped_column(String(120))
    error: Mapped[str | None] = mapped_column(Text)
    applied_refs: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    applied_at: Mapped[datetime | None]
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
    # additive (agent B)
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # normalised AI output (for learning)
    confirmed_json: Mapped[list[str]] = mapped_column(JSON, default=list)  # JSON pointers a human verified
    strategy: Mapped[str | None] = mapped_column(String(16))  # text | vision | ocr
    job_id: Mapped[str | None] = mapped_column(String(32))
