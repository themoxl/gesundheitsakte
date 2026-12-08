"""Router of the pharmacy module (Hausapotheke), mounted at ``/api/v1/pharmacy``.

Access: person items need read/write access to the person; household items (``personId`` null) are
readable by every logged-in user and writable by admins and members with write access to at least one
person (``app.modules.medcommon.access``).
"""

from __future__ import annotations

from datetime import date
from hashlib import sha256

from fastapi import APIRouter, Query, status
from sqlalchemy import or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.core.auth import AdminUser, CurrentUser, User, accessible_person_ids, require_person_access
from app.core.persons.models import Person
from app.core.settings.service import set_setting
from app.db import SessionDep
from app.errors import bad_request, conflict, not_found
from app.modules.medcommon.access import require_shared_write
from app.modules.medcommon.barcodes import parse_package_code
from app.modules.medcommon.codes import is_valid_pzn, normalize_pzn
from app.modules.medcommon.expiry import SOON_MONTHS, last_day_of_month
from app.modules.medcommon.models import MedicationSupply
from app.modules.medcommon.pzn import get_pzn
from app.modules.medcommon.supply import lead_days_setting
from app.modules.pharmacy.models import PharmacyItem, PharmacyReceipt
from app.modules.pharmacy.schemas import (
    ExpiryCounts,
    ExpiryState,
    ItemScope,
    ItemStatus,
    ItemSuggestion,
    PharmacyInventory,
    PharmacyItemCreate,
    PharmacyItemRead,
    PharmacyItemUpdate,
    PharmacyOverview,
    PharmacyReceiptCreate,
    PharmacyReceiptRead,
    PharmacySettingsRead,
    PharmacySettingsUpdate,
    PznInfo,
    ReachItem,
    ScanParseRequest,
    ScanParseResult,
)
from app.modules.pharmacy.service import (
    HOUSEHOLD_PERSON_SETTING,
    household_person_id,
    item_expiry,
    item_reads,
    reach_items,
    sync_stock,
    today_local,
    visible_items,
)
from app.schemas import Page

router = APIRouter()


def check_item_access(session: Session, user: User, person_id: str | None, *, write: bool) -> None:
    if person_id is None:
        if write:
            require_shared_write(session, user)
        return
    require_person_access(session, user, person_id, write=write)


def _get(session: Session, user: User, item_id: str, *, write: bool = False) -> PharmacyItem:
    item = session.get(PharmacyItem, item_id)
    if item is None:
        raise not_found("pharmacy_item")
    check_item_access(session, user, item.person_id, write=write)
    return item


def _validate(session: Session, fields: dict, person_id: str | None) -> dict:
    if fields.get("pzn"):
        normalized = normalize_pzn(fields["pzn"])
        if normalized is None or not is_valid_pzn(normalized):
            raise bad_request("invalid_pzn", "PZN has a wrong format or check digit")
        fields["pzn"] = normalized
    elif "pzn" in fields:
        fields["pzn"] = None
    if fields.get("medication_id"):
        supply = session.scalar(
            select(MedicationSupply).where(MedicationSupply.medication_id == fields["medication_id"])
        )
        if supply is None or person_id is None or supply.person_id != person_id:
            raise bad_request("invalid_medication", "Medication not found for this person")
    if fields.get("expiry") and fields.get("expiry_precision") == "month":
        expiry = fields["expiry"]
        fields["expiry"] = last_day_of_month(expiry.year, expiry.month)
    if fields.get("expiry") and not fields.get("expiry_precision") and "expiry_precision" in fields:
        fields["expiry_precision"] = "day"
    for key in ("name", "batch", "serial", "location", "unit", "strength", "form"):
        if isinstance(fields.get(key), str):
            fields[key] = fields[key].strip() or None
    return fields


def _serialized_matches(
    session: Session,
    user: User,
    pzn: str | None,
    gtin: str | None,
    serial: str | None,
    *,
    exclude_id: str | None = None,
) -> list[PharmacyItem]:
    if not serial or not (pzn or gtin):
        return []
    product = []
    if pzn:
        product.append(PharmacyItem.pzn == pzn)
    if gtin:
        product.append(PharmacyItem.gtin == gtin)
    query = select(PharmacyItem).where(PharmacyItem.serial == serial, or_(*product))
    if exclude_id is not None:
        query = query.where(PharmacyItem.id != exclude_id)
    allowed = accessible_person_ids(session, user)
    if allowed is not None:
        query = query.where(or_(PharmacyItem.person_id.is_(None), PharmacyItem.person_id.in_(allowed)))
    return list(session.scalars(query))


def _reject_duplicate(session: Session, user: User, item: PharmacyItem) -> None:
    if _serialized_matches(session, user, item.pzn, item.gtin, item.serial, exclude_id=item.id):
        raise conflict("duplicate_package", "This product and serial number are already recorded")


def _new_item_fields(session: Session, fields: dict, person_id: str | None) -> dict:
    fields = _validate(session, fields, person_id)
    if not fields.get("name"):
        raise bad_request("name_required", "Name is required")
    fields["unit"] = fields.get("unit") or "Stück"
    if fields.get("remaining") is not None and not fields.get("remaining_counted_on"):
        fields["remaining_counted_on"] = today_local()
    return fields


# --- items -------------------------------------------------------------------------------------------


@router.get("/items", response_model=Page[PharmacyItemRead])
def list_items(
    user: CurrentUser,
    session: SessionDep,
    person_id: str | None = None,
    scope: ItemScope | None = None,
    status_: list[ItemStatus] | None = Query(None, alias="status"),
    state: list[ExpiryState] | None = Query(None),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
) -> Page[PharmacyItemRead]:
    """``person_id`` -> the person's items plus household items (``scope=person``, default);
    ``scope=household`` -> household only; ``scope=all`` -> everything the user may read."""
    if person_id:
        require_person_access(session, user, person_id)
    effective_scope = scope or ("person" if person_id else "all")
    if effective_scope == "person" and not person_id:
        raise bad_request("person_required", "person_id is required for scope=person")
    rows = visible_items(session, user, person_id=person_id, scope=effective_scope, statuses=status_)
    if q:
        needle = q.casefold()
        rows = [
            i
            for i in rows
            if needle in i.name.casefold() or needle in (i.pzn or "") or needle in (i.location or "").casefold()
        ]
    reads = item_reads(session, rows)
    if state:
        reads = [r for r in reads if r.expiry_state in state]
    return Page(items=reads[offset : offset + limit], total=len(reads))


@router.post("/items", response_model=PharmacyItemRead, status_code=status.HTTP_201_CREATED)
def create_item(body: PharmacyItemCreate, user: CurrentUser, session: SessionDep) -> PharmacyItemRead:
    check_item_access(session, user, body.person_id, write=True)
    fields = _new_item_fields(session, body.model_dump(by_alias=False), body.person_id)
    item = PharmacyItem(**fields)
    session.add(item)
    session.flush()
    _reject_duplicate(session, user, item)
    sync_stock(session, [item.medication_id])
    session.commit()
    return item_reads(session, [item])[0]


@router.get("/items/{item_id}", response_model=PharmacyItemRead)
def get_item(item_id: str, user: CurrentUser, session: SessionDep) -> PharmacyItemRead:
    return item_reads(session, [_get(session, user, item_id)])[0]


@router.patch("/items/{item_id}", response_model=PharmacyItemRead)
def update_item(item_id: str, body: PharmacyItemUpdate, user: CurrentUser, session: SessionDep) -> PharmacyItemRead:
    item = _get(session, user, item_id, write=True)
    fields = body.model_dump(exclude_unset=True, by_alias=False)
    new_person = fields.get("person_id", item.person_id)
    if "person_id" in fields and new_person != item.person_id:
        check_item_access(session, user, new_person, write=True)
        fields["receipt_id"] = None
        if item.medication_id and "medication_id" not in fields:
            fields["medication_id"] = None  # a link to the old person's medication makes no sense any more
    for key in ("name", "unit", "status"):
        if key in fields and fields[key] is None:
            fields.pop(key)
    if "expiry" in fields and "expiry_precision" not in fields:
        fields["expiry_precision"] = item.expiry_precision or "day"
    fields = _validate(session, fields, new_person)
    if "remaining" in fields and "remaining_counted_on" not in fields:
        fields["remaining_counted_on"] = today_local()
    old_medication = item.medication_id
    old_identity = (item.pzn, item.gtin, item.serial)
    for key, value in fields.items():
        setattr(item, key, value)
    session.flush()
    if old_identity != (item.pzn, item.gtin, item.serial):
        _reject_duplicate(session, user, item)
    sync_stock(session, [old_medication, item.medication_id])
    session.commit()
    return item_reads(session, [item])[0]


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: str, user: CurrentUser, session: SessionDep) -> None:
    item = _get(session, user, item_id, write=True)
    medication_id = item.medication_id
    session.delete(item)
    session.flush()
    sync_stock(session, [medication_id])
    session.commit()


@router.get("/locations", response_model=list[str])
def list_locations(user: CurrentUser, session: SessionDep) -> list[str]:
    allowed = accessible_person_ids(session, user)
    query = select(PharmacyItem.location).where(PharmacyItem.location.is_not(None)).distinct()
    if allowed is not None:
        query = query.where(or_(PharmacyItem.person_id.in_(allowed), PharmacyItem.person_id.is_(None)))
    return sorted({loc for loc in session.scalars(query) if loc})


# --- scan --------------------------------------------------------------------------------------------


@router.post("/scan/parse", response_model=ScanParseResult)
def parse_scan(body: ScanParseRequest, user: CurrentUser, session: SessionDep) -> ScanParseResult:
    """Parse a package code (IFA/GS1 DataMatrix, Code 39 PZN, NTIN) sent unchanged by the scanner.

    Nothing is stored; the user confirms the suggested item (``POST /items``)."""
    today = today_local()
    scan = parse_package_code(body.raw, today)
    entry = get_pzn(session, scan.pzn) if scan.pzn else None
    known = (
        PznInfo(
            pzn=entry.pzn,
            name=entry.name,
            strength=entry.strength,
            form=entry.form,
            pack_size=entry.pack_size,
            pack_unit=entry.pack_unit,
        )
        if entry
        else None
    )
    duplicates = _serialized_matches(session, user, scan.pzn, scan.gtin, scan.serial)
    suggestion = ItemSuggestion(
        name=known.name if known else None,
        pzn=scan.pzn,
        gtin=scan.gtin,
        batch=scan.batch,
        serial=scan.serial,
        expiry=scan.expiry,
        expiry_precision=scan.expiry_precision,
        quantity=known.pack_size if known else None,
        unit=known.pack_unit if known and known.pack_unit else "Stück",
        strength=known.strength if known else None,
        form=known.form if known else None,
    )
    return ScanParseResult(
        scan=scan, known=known, duplicates=item_reads(session, duplicates, today), suggestion=suggestion
    )


# --- overview, medications, settings -----------------------------------------------------------------


@router.get("/overview", response_model=PharmacyOverview)
def overview(user: CurrentUser, session: SessionDep, person_id: str | None = None) -> PharmacyOverview:
    """Expiry state counts (person + household, or household only) and the Reichweite of the person's
    active medications with linked packages."""
    today = today_local()
    if person_id:
        require_person_access(session, user, person_id)
        items = visible_items(session, user, person_id=person_id, scope="person", statuses=["in_stock"])
    else:
        items = visible_items(session, user, person_id=None, scope="household", statuses=["in_stock"])
    counts = ExpiryCounts()
    opened = 0
    for item in items:
        _, _, state = item_expiry(item, today)
        setattr(counts, state, getattr(counts, state) + 1)
        opened += 1 if item.opened_at else 0
    return PharmacyOverview(
        counts=counts,
        opened=opened,
        reach=reach_items(session, [person_id]) if person_id else [],
        soon_months=SOON_MONTHS,
        lead_days=lead_days_setting(session),
    )


@router.get("/medications", response_model=list[ReachItem])
def list_linkable_medications(person_id: str, user: CurrentUser, session: SessionDep) -> list[ReachItem]:
    """Active medications of the person (from the shared supply table) to link packages to."""
    require_person_access(session, user, person_id)
    return reach_items(session, [person_id])


def _inventory_medication(session: Session, user: User, medication_id: str, *, write: bool = False) -> MedicationSupply:
    supply = session.scalar(select(MedicationSupply).where(MedicationSupply.medication_id == medication_id))
    if supply is None:
        raise not_found("medication")
    require_person_access(session, user, supply.person_id, write=write)
    return supply


@router.get("/medications/{medication_id}/inventory", response_model=PharmacyInventory)
def medication_inventory(medication_id: str, user: CurrentUser, session: SessionDep) -> PharmacyInventory:
    supply = _inventory_medication(session, user, medication_id)
    items = list(
        session.scalars(
            select(PharmacyItem).where(
                PharmacyItem.medication_id == medication_id,
                PharmacyItem.person_id == supply.person_id,
                PharmacyItem.status == "in_stock",
            )
        )
    )
    reads = sorted(item_reads(session, items), key=lambda item: (item.effective_expiry or date.max, item.id))
    receipts = session.scalars(
        select(PharmacyReceipt)
        .where(PharmacyReceipt.medication_id == medication_id, PharmacyReceipt.person_id == supply.person_id)
        .order_by(PharmacyReceipt.received_on.desc(), PharmacyReceipt.created_at.desc(), PharmacyReceipt.id)
        .limit(10)
    )
    return PharmacyInventory(
        medication_id=medication_id,
        person_id=supply.person_id,
        name=supply.name,
        pzn=supply.pzn,
        items=reads,
        receipts=[PharmacyReceiptRead.model_validate(receipt) for receipt in receipts],
    )


@router.post(
    "/medications/{medication_id}/receipts", response_model=PharmacyReceiptRead, status_code=status.HTTP_201_CREATED
)
def record_receipt(
    medication_id: str, body: PharmacyReceiptCreate, user: CurrentUser, session: SessionDep
) -> PharmacyReceiptRead:
    supply = _inventory_medication(session, user, medication_id, write=True)
    package_count = sum(package.count for package in body.packages)
    if package_count > 50:
        raise bad_request("too_many_packages", "A receipt can include up to 50 packages")
    today = today_local()
    received_on = body.received_on or today
    if received_on > today:
        raise bad_request("receipt_date_in_future", "The receipt date cannot be in the future")

    # Reserve the request ID before looking for duplicates. SQLite serializes writes, so two requests
    # cannot both check the same serial against the same pre-insert inventory.
    request_hash = sha256(body.model_dump_json().encode()).hexdigest()
    inserted = session.scalar(
        insert(PharmacyReceipt)
        .values(
            id=body.id,
            person_id=supply.person_id,
            medication_id=medication_id,
            received_on=received_on,
            package_count=package_count,
            request_hash=request_hash,
        )
        .on_conflict_do_nothing(index_elements=[PharmacyReceipt.id])
        .returning(PharmacyReceipt.id)
    )
    receipt = session.get(PharmacyReceipt, body.id)
    assert receipt is not None
    if inserted is None:
        if receipt.medication_id != medication_id or receipt.request_hash != request_hash:
            raise conflict("receipt_id_conflict", "This request ID belongs to another receipt")
        return PharmacyReceiptRead.model_validate(receipt)

    for package in body.packages:
        fields = _new_item_fields(
            session,
            package.model_dump(by_alias=False, exclude={"count", "medication_id", "person_id", "status"}),
            supply.person_id,
        )
        fields.update(person_id=supply.person_id, medication_id=medication_id, receipt_id=receipt.id)
        if fields.get("serial") and package.count != 1:
            raise bad_request("serialized_package_count", "A serialized package can be added only once")
        items = [PharmacyItem(**fields) for _ in range(package.count)]
        session.add_all(items)
        if fields.get("serial"):
            session.flush()
            _reject_duplicate(session, user, items[0])
    session.flush()
    sync_stock(session, [medication_id], today)
    session.commit()
    return PharmacyReceiptRead.model_validate(receipt)


@router.get("/settings", response_model=PharmacySettingsRead)
def get_settings(_user: CurrentUser, session: SessionDep) -> PharmacySettingsRead:
    return PharmacySettingsRead(
        household_person_id=household_person_id(session), reorder_lead_days=lead_days_setting(session)
    )


@router.put("/settings", response_model=PharmacySettingsRead)
def put_settings(body: PharmacySettingsUpdate, _admin: AdminUser, session: SessionDep) -> PharmacySettingsRead:
    """Global (admin): who receives reminders for household packages; lead time for "Rezept holen bis"."""
    fields = body.model_dump(exclude_unset=True, by_alias=False)
    if "household_person_id" in fields:
        person_id = fields["household_person_id"]
        if person_id and session.get(Person, person_id) is None:
            raise not_found("person")
        set_setting(session, HOUSEHOLD_PERSON_SETTING, person_id or None)
    if fields.get("reorder_lead_days") is not None:
        set_setting(session, "pharmacy.reorder_lead_days", int(fields["reorder_lead_days"]))
    session.commit()
    return get_settings(_admin, session)
