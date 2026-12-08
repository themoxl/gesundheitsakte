"""Supply read model sync and "Reichweite" (days of supply).

Writers (services commit nothing, the endpoint commits):

* medications -> :func:`upsert_medication_supply` / :func:`delete_medication_supply`
* pharmacy    -> :func:`set_stock`

Reichweite = stock counted on ``stock_counted_on`` divided by the daily amount of the current schedule
(only when the units match, e.g. "Stück" and "Tabletten"). "Rezept holen bis" = reach end minus a lead time
(setting ``pharmacy.reorder_lead_days``, default 7) - a calendar convenience, not medical advice.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.modules.medcommon.models import MedicationSupply
from app.modules.medcommon.units import normalize_unit

DEFAULT_LEAD_DAYS = 7
ReachStatus = Literal["ok", "inactive", "as_needed", "no_schedule", "no_stock", "unit_mismatch"]


def get_supply(session: Session, medication_id: str) -> MedicationSupply | None:
    return session.scalar(select(MedicationSupply).where(MedicationSupply.medication_id == medication_id))


def upsert_medication_supply(
    session: Session,
    *,
    medication_id: str,
    person_id: str,
    name: str,
    status: str,
    as_needed: bool,
    pzn: str | None,
    daily_amount: float | None,
    dose_unit: str | None,
    schedule_label: str | None,
    schedule_since: date | None,
) -> MedicationSupply:
    row = get_supply(session, medication_id)
    if row is None:
        row = MedicationSupply(medication_id=medication_id, person_id=person_id, name=name, stock_by_unit={})
        session.add(row)
    row.person_id, row.name, row.status, row.as_needed, row.pzn = person_id, name, status, as_needed, pzn
    row.daily_amount, row.dose_unit = daily_amount, dose_unit
    row.schedule_label, row.schedule_since = schedule_label, schedule_since
    session.flush()
    return row


def delete_medication_supply(session: Session, medication_id: str) -> None:
    row = get_supply(session, medication_id)
    if row is not None:
        session.delete(row)
        session.flush()


def set_stock(
    session: Session, medication_id: str, stock_by_unit: dict[str, float], counted_on: date | None, item_count: int
) -> None:
    row = get_supply(session, medication_id)
    if row is None:
        return
    row.stock_by_unit = dict(stock_by_unit)
    row.stock_counted_on = counted_on
    row.stock_item_count = item_count
    row.stock_updated_at = utcnow()
    session.flush()


@dataclass(frozen=True)
class Reach:
    status: ReachStatus
    daily_amount: float | None = None
    unit: str | None = None
    stock: float | None = None
    days: int | None = None
    counted_on: date | None = None
    reach_until: date | None = None
    reorder_by: date | None = None


def compute_reach(supply: MedicationSupply, lead_days: int = DEFAULT_LEAD_DAYS) -> Reach:
    """Pure computation on the supply row (no DB access)."""
    if supply.status != "active":
        return Reach("inactive")
    if supply.as_needed:
        return Reach("as_needed")
    if not supply.daily_amount:
        return Reach("no_schedule")
    stock_by_unit = supply.stock_by_unit or {}
    if not stock_by_unit or supply.stock_counted_on is None:
        return Reach("no_stock", daily_amount=supply.daily_amount, unit=supply.dose_unit)
    unit_key = normalize_unit(supply.dose_unit) or "piece"
    stock = stock_by_unit.get(unit_key)
    if stock is None:
        return Reach("unit_mismatch", daily_amount=supply.daily_amount, unit=supply.dose_unit)
    days = math.floor(float(stock) / supply.daily_amount + 1e-9)
    until = supply.stock_counted_on + timedelta(days=days)
    return Reach(
        "ok",
        daily_amount=supply.daily_amount,
        unit=supply.dose_unit,
        stock=float(stock),
        days=days,
        counted_on=supply.stock_counted_on,
        reach_until=until,
        reorder_by=until - timedelta(days=max(0, lead_days)),
    )


def lead_days_setting(session: Session) -> int:
    from app.core.settings.service import get_setting

    value = get_setting(session, "pharmacy.reorder_lead_days", default=DEFAULT_LEAD_DAYS)
    try:
        return max(0, min(60, int(value)))
    except (TypeError, ValueError):
        return DEFAULT_LEAD_DAYS
