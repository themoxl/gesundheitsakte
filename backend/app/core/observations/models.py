"""Measurements: labs AND vitals in one table (plan.md §6 "Messwerte", modelled after FHIR Observation).

Rules: ``raw_*`` is never overwritten (normalisation is a derived view); reference ranges belong to the
observation, not to the code; only AI-extracted values need review (``verified_at`` is set for manual
entries and device data).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Float, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin

OBSERVATION_CATEGORIES = ("laboratory", "vital-signs", "activity", "survey", "other")


class ObservationCode(TimestampMixin, Base):
    """Catalog code (slug id) from ``catalog/observations/*.yaml`` or created by the user."""

    __tablename__ = "observation_code"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # slug, e.g. "hba1c", "bp_systolic"
    category: Mapped[str] = mapped_column(String(32), index=True)
    loinc: Mapped[str | None] = mapped_column(String(16), index=True)
    names: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # {"de": "...", "en": "..."}
    canonical_unit: Mapped[str | None] = mapped_column(String(32))  # UCUM
    molar_mass: Mapped[float | None] = mapped_column(Float)  # g/mol, for mg/dL <-> mmol/L
    plausible_min: Mapped[float | None] = mapped_column(Float)
    plausible_max: Mapped[float | None] = mapped_column(Float)
    decimals: Mapped[int | None]
    value_type: Mapped[str] = mapped_column(String(16), default="quantity")  # quantity | text | ordinal
    panel: Mapped[str | None] = mapped_column(String(64), index=True)  # grouping, e.g. "blutbild"
    sort_order: Mapped[int] = mapped_column(default=1000)
    description: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # {"de": "...", "en": "..."}
    source: Mapped[str] = mapped_column(String(16), default="catalog")  # catalog | user
    catalog_file: Mapped[str | None] = mapped_column(String(200))


class CodeAlias(IdMixin, Base):
    __tablename__ = "code_alias"
    __table_args__ = (UniqueConstraint("code_id", "alias"),)

    code_id: Mapped[str] = mapped_column(String(64), ForeignKey("observation_code.id", ondelete="CASCADE"), index=True)
    alias: Mapped[str] = mapped_column(String(200), index=True)  # normalised with app.text.normalize_key
    display: Mapped[str] = mapped_column(String(200), default="")  # as written
    lang: Mapped[str | None] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(16), default="catalog")  # catalog | user


class UnitAlias(IdMixin, Base):
    """Raw unit spelling -> UCUM. ``exact`` rows keep the spelling as printed and are matched case-sensitively
    before the normalised ones (``G/l`` = 10*9/L vs ``g/l`` = g/L)."""

    __tablename__ = "unit_alias"
    __table_args__ = (UniqueConstraint("raw", "exact"),)

    raw: Mapped[str] = mapped_column(String(64))  # normalised raw spelling, e.g. "tsd/µl" (exact: as printed)
    ucum: Mapped[str] = mapped_column(String(64))  # e.g. "10*3/uL"
    source: Mapped[str] = mapped_column(String(16), default="catalog")
    exact: Mapped[bool] = mapped_column(default=False)


class Observation(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    __tablename__ = "observation"
    __table_args__ = (
        Index("ix_observation_person_code_time", "person_id", "code", "effective_at"),
        Index(
            "uq_observation_source_ref",
            "person_id",
            "source",
            "source_ref",
            unique=True,
            sqlite_where=text("source_ref IS NOT NULL"),
        ),
    )

    category: Mapped[str] = mapped_column(String(32), index=True)  # laboratory | vital-signs | ...
    code: Mapped[str | None] = mapped_column(String(64), ForeignKey("observation_code.id", ondelete="SET NULL"))
    loinc: Mapped[str | None] = mapped_column(String(16))
    value_num: Mapped[float | None] = mapped_column(Float)
    comparator: Mapped[str | None] = mapped_column(String(2))  # < > <= >=
    value_text: Mapped[str | None] = mapped_column(String(200))  # "negativ", "++"
    unit: Mapped[str | None] = mapped_column(String(32))  # UCUM after unit alias
    value_canonical: Mapped[float | None] = mapped_column(Float)
    unit_canonical: Mapped[str | None] = mapped_column(String(32))
    effective_at: Mapped[datetime] = mapped_column(index=True)
    effective_precision: Mapped[str] = mapped_column(String(8), default="datetime")  # date | datetime
    group_id: Mapped[str | None] = mapped_column(String(32), index=True)  # e.g. BP systolic+diastolic+pulse
    context_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # site, arm, posture ...
    note: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(64), default="manual")  # manual | csv | document | integration:<n>
    source_ref: Mapped[str | None] = mapped_column(String(200))  # external id against duplicates
    device: Mapped[str | None] = mapped_column(String(120))
    document_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("document.id", ondelete="SET NULL"))
    page_no: Mapped[int | None]
    capture_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("capture.id", ondelete="SET NULL"))
    extraction_method: Mapped[str | None] = mapped_column(String(32))  # text_layer | ocr | vision | parser
    model: Mapped[str | None] = mapped_column(String(120))
    checks_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    verified_at: Mapped[datetime | None]
    # lab-only (raw values are never overwritten)
    raw_name: Mapped[str | None] = mapped_column(String(200))
    raw_value: Mapped[str | None] = mapped_column(String(100))
    raw_unit: Mapped[str | None] = mapped_column(String(64))
    raw_reference: Mapped[str | None] = mapped_column(String(120))
    ref_low: Mapped[float | None] = mapped_column(Float)
    ref_high: Mapped[float | None] = mapped_column(Float)
    ref_text: Mapped[str | None] = mapped_column(String(120))
    lab_flag: Mapped[str | None] = mapped_column(String(8))  # H, L, +, ...
    lab_name: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
