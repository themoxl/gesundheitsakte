"""Services of the pharmacy module (no commits)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.auth import accessible_person_ids
from app.core.auth.models import User
from app.core.settings.service import get_setting
from app.i18n import DISPLAY_TZ
from app.modules.medcommon.codes import is_valid_pzn
from app.modules.medcommon.expiry import effective_expiry, expiry_state
from app.modules.medcommon.models import MedicationSupply
from app.modules.medcommon.supply import compute_reach, lead_days_setting, set_stock
from app.modules.medcommon.units import normalize_unit
from app.modules.pharmacy.models import PharmacyItem
from app.modules.pharmacy.schemas import ExpiryState, PharmacyItemRead, ReachItem

HOUSEHOLD_PERSON_SETTING = "pharmacy.household_person_id"


def today_local() -> date:
    return datetime.now(DISPLAY_TZ).date()


def item_expiry(item: PharmacyItem, today: date) -> tuple[date | None, str | None, ExpiryState]:
    effective, source = effective_expiry(item.expiry, item.opened_at, item.use_within_days)
    return effective, source, expiry_state(effective, today)


def item_reads(session: Session, items: Sequence[PharmacyItem], today: date | None = None) -> list[PharmacyItemRead]:
    today = today or today_local()
    med_ids = {i.medication_id for i in items if i.medication_id}
    names = (
        {
            s.medication_id: s.name
            for s in session.scalars(select(MedicationSupply).where(MedicationSupply.medication_id.in_(med_ids)))
        }
        if med_ids
        else {}
    )
    out: list[PharmacyItemRead] = []
    for item in items:
        effective, source, state = item_expiry(item, today)
        out.append(
            PharmacyItemRead(
                id=item.id,
                person_id=item.person_id,
                household=item.person_id is None,
                name=item.name,
                pzn=item.pzn,
                pzn_valid=is_valid_pzn(item.pzn) if item.pzn else None,
                gtin=item.gtin,
                batch=item.batch,
                serial=item.serial,
                expiry=item.expiry,
                expiry_precision=item.expiry_precision,  # type: ignore[arg-type]
                effective_expiry=effective,
                expiry_source=source,  # type: ignore[arg-type]
                expiry_state=state,
                quantity=item.quantity,
                remaining=item.remaining,
                remaining_counted_on=item.remaining_counted_on,
                unit=item.unit,
                strength=item.strength,
                form=item.form,
                location=item.location,
                opened_at=item.opened_at,
                use_within_days=item.use_within_days,
                medication_id=item.medication_id,
                medication_name=names.get(item.medication_id or ""),
                receipt_id=item.receipt_id,
                status=item.status,  # type: ignore[arg-type]
                notes=item.notes,
                source=item.source,
                raw_code=item.raw_code,
                document_id=item.document_id,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
        )
    return out


def visible_items(
    session: Session,
    user: User,
    *,
    person_id: str | None,
    scope: str,
    statuses: Iterable[str] | None = None,
) -> list[PharmacyItem]:
    """Items for a person (+ household), household only, or all items the user may read."""
    query = select(PharmacyItem)
    if scope == "household":
        query = query.where(PharmacyItem.person_id.is_(None))
    elif scope == "person" and person_id:
        query = query.where(or_(PharmacyItem.person_id == person_id, PharmacyItem.person_id.is_(None)))
    else:
        allowed = accessible_person_ids(session, user)
        if allowed is not None:
            query = query.where(or_(PharmacyItem.person_id.in_(allowed), PharmacyItem.person_id.is_(None)))
    if statuses:
        query = query.where(PharmacyItem.status.in_(list(statuses)))
    return list(session.scalars(query.order_by(PharmacyItem.name, PharmacyItem.expiry)))


def household_person_id(session: Session) -> str | None:
    value = get_setting(session, HOUSEHOLD_PERSON_SETTING)
    return value if isinstance(value, str) and value else None


def stock_counts(items: Iterable[PharmacyItem], today: date) -> tuple[dict[str, float], date | None, int]:
    """Stock per unit key of the in-stock, not expired packages (``remaining`` or, unopened, ``quantity``)."""
    stock: dict[str, float] = {}
    counted: date | None = None
    count = 0
    for item in items:
        if item.status != "in_stock":
            continue
        _, _, state = item_expiry(item, today)
        if state == "expired":
            continue
        amount = item.remaining if item.remaining is not None else item.quantity
        if amount is None:
            continue
        key = normalize_unit(item.unit) or "piece"
        stock[key] = stock.get(key, 0.0) + float(amount)
        day = item.remaining_counted_on or item.created_at.astimezone(DISPLAY_TZ).date()
        counted = day if counted is None or day > counted else counted
        count += 1
    return stock, counted, count


def sync_stock(session: Session, medication_ids: Iterable[str | None], today: date | None = None) -> None:
    """Recompute the stock of the given medications in the shared supply table."""
    today = today or today_local()
    for medication_id in {m for m in medication_ids if m}:
        items = session.scalars(select(PharmacyItem).where(PharmacyItem.medication_id == medication_id))
        stock, counted, count = stock_counts(items, today)
        set_stock(session, medication_id, stock, counted, count)


def reach_items(session: Session, person_ids: Iterable[str]) -> list[ReachItem]:
    ids = list(person_ids)
    if not ids:
        return []
    lead = lead_days_setting(session)
    rows = session.scalars(
        select(MedicationSupply)
        .where(MedicationSupply.person_id.in_(ids), MedicationSupply.status == "active")
        .order_by(MedicationSupply.name)
    )
    out: list[ReachItem] = []
    for supply in rows:
        reach = compute_reach(supply, lead)
        out.append(
            ReachItem(
                medication_id=supply.medication_id,
                person_id=supply.person_id,
                name=supply.name,
                status=reach.status,
                schedule_label=supply.schedule_label,
                daily_amount=reach.daily_amount,
                unit=reach.unit,
                stock=reach.stock,
                days=reach.days,
                counted_on=reach.counted_on,
                reach_until=reach.reach_until,
                reorder_by=reach.reorder_by,
                item_count=supply.stock_item_count,
            )
        )
    return out
