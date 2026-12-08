"""Shared tables of the medication area (imported by the ``medications`` and ``pharmacy`` plugins).

``medcommon_pzn``     Local PZN -> name cache (plan.md §10: there is no free PZN database, the app learns
                      names from the user, from package photos or BMP plans). Global, not person data.
``medcommon_supply``  Supply read model per medication: the medications module writes name, status and the
                      daily amount from the current schedule; the pharmacy module writes the stock of the
                      packages linked to the medication (per unit). Both modules compute the "Reichweite"
                      from this row without importing each other.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

PZN_SOURCES = ("manual", "package_photo", "bmp", "plan_photo", "scan")


class PznEntry(TimestampMixin, Base):
    __tablename__ = "medcommon_pzn"

    pzn: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    strength: Mapped[str | None] = mapped_column(String(120))
    form: Mapped[str | None] = mapped_column(String(120))
    pack_size: Mapped[float | None] = mapped_column(Float)
    pack_unit: Mapped[str | None] = mapped_column(String(40))
    ingredients: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    atc: Mapped[str | None] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(16), default="manual")
    updated_by: Mapped[str | None] = mapped_column(String(32))


class MedicationSupply(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "medcommon_supply"

    medication_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="active")
    as_needed: Mapped[bool] = mapped_column(default=False)
    pzn: Mapped[str | None] = mapped_column(String(8))
    daily_amount: Mapped[float | None] = mapped_column(Float)
    dose_unit: Mapped[str | None] = mapped_column(String(60))
    schedule_label: Mapped[str | None] = mapped_column(String(80))
    schedule_since: Mapped[date | None]
    stock_by_unit: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # {"piece": 40.0}
    stock_counted_on: Mapped[date | None]
    stock_item_count: Mapped[int] = mapped_column(default=0)
    stock_updated_at: Mapped[datetime | None]
