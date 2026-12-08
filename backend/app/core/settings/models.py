from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin

GLOBAL_OWNER = "global"


class AppSetting(IdMixin, TimestampMixin, Base):
    """Key/value setting. ``owner`` is ``"global"`` or a user id (per-user override)."""

    __tablename__ = "app_setting"
    __table_args__ = (UniqueConstraint("owner", "key"),)

    owner: Mapped[str] = mapped_column(String(32), default=GLOBAL_OWNER, index=True)
    key: Mapped[str] = mapped_column(String(120))
    value: Mapped[Any] = mapped_column(JSON)
