"""Tables of the pharmacy module (``create_all``; no Alembic revision during the parallel phase)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

ITEM_STATUSES = ("in_stock", "used_up", "disposed")  # vorhanden | aufgebraucht | entsorgt
ITEM_SOURCES = ("manual", "scan", "photo")


class PharmacyReceipt(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """One pickup of one medication, including the original count after packs are consumed."""

    __tablename__ = "pharmacy_receipt"

    medication_id: Mapped[str] = mapped_column(
        ForeignKey("medcommon_supply.medication_id", ondelete="CASCADE"), index=True
    )
    received_on: Mapped[date]
    package_count: Mapped[int]
    request_hash: Mapped[str] = mapped_column(String(64))


class PharmacyItem(IdMixin, TimestampMixin, Base):
    """One package in the Hausapotheke. ``person_id`` NULL = household item (shared by the family).

    ``expiry`` is the last day of the month when ``expiry_precision == "month"`` (codes with ``DD=00`` or
    printed "03/2027"). ``remaining_counted_on`` = when ``remaining`` was last counted (basis of the
    Reichweite). ``raw_code`` keeps the scanned code unchanged.
    """

    __tablename__ = "pharmacy_item"

    person_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(300))
    pzn: Mapped[str | None] = mapped_column(String(8), index=True)
    gtin: Mapped[str | None] = mapped_column(String(14))
    batch: Mapped[str | None] = mapped_column(String(40))
    serial: Mapped[str | None] = mapped_column(String(40))
    expiry: Mapped[date | None] = mapped_column(index=True)
    expiry_precision: Mapped[str | None] = mapped_column(String(8))
    quantity: Mapped[float | None] = mapped_column(Float)
    remaining: Mapped[float | None] = mapped_column(Float)
    remaining_counted_on: Mapped[date | None]
    unit: Mapped[str] = mapped_column(String(40), default="Stück")
    strength: Mapped[str | None] = mapped_column(String(120))
    form: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(120))
    opened_at: Mapped[date | None]
    use_within_days: Mapped[int | None] = mapped_column(Integer)
    medication_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("medcommon_supply.medication_id", ondelete="SET NULL"), index=True
    )
    receipt_id: Mapped[str | None] = mapped_column(ForeignKey("pharmacy_receipt.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="in_stock", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    raw_code: Mapped[str | None] = mapped_column(String(400))
    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
