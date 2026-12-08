"""Router of the medications module, mounted at ``/api/v1/medications``."""

from __future__ import annotations

from fastapi import APIRouter, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.capture.api import CaptureRead, run_checks
from app.core.capture.models import Capture
from app.core.providers.models import Provider
from app.db import SessionDep, utcnow
from app.deps import RegistryDep
from app.errors import bad_request, conflict, not_found
from app.modules.medcommon.access import require_shared_write
from app.modules.medcommon.codes import is_valid_pzn, normalize_pzn
from app.modules.medcommon.pzn import get_pzn, lookup_many, upsert_pzn
from app.modules.medications.bmp import BmpError, combine_pages, decode_payload
from app.modules.medications.capture import (
    BmpPayload,
    PlanPhotoPayload,
    merge_photo_names,
    patient_matches,
    payload_from_plan,
)
from app.modules.medications.models import AtcCode, Medication
from app.modules.medications.schemas import (
    AtcRead,
    AtcStatus,
    BmpMergeRequest,
    BmpParseRequest,
    BmpParseResult,
    Ingredient,
    MedicationCreate,
    MedicationDetail,
    MedicationPlanRead,
    MedicationRead,
    MedicationStatus,
    MedicationUpdate,
    PlanPerson,
    PlanRow,
    PlanSection,
    PznRead,
    PznUpsert,
    ScheduleInput,
)
from app.modules.medications.service import (
    apply_fields,
    last_changed_at,
    medication_detail,
    medication_reads,
    person_medications,
    remove_supply,
    set_schedule,
    sync_supply,
    touch,
)
from app.schemas import Page

router = APIRouter()


def _get(session: Session, user: User, medication_id: str, *, write: bool = False) -> Medication:
    medication = session.get(Medication, medication_id)
    if medication is None:
        raise not_found("medication")
    require_person_access(session, user, medication.person_id, write=write)
    return medication


def _check_pzn(value: str | None) -> None:
    if value is None or not value.strip():
        return
    normalized = normalize_pzn(value)
    if normalized is None or not is_valid_pzn(normalized):
        raise bad_request("invalid_pzn", "PZN has a wrong format or check digit")


def _check_prescriber(session: Session, prescriber_id: str | None) -> None:
    if prescriber_id and session.get(Provider, prescriber_id) is None:
        raise bad_request("unknown_provider", "Prescriber not found")


def _check_dates(start, end) -> None:
    if start and end and end < start:
        raise bad_request("end_before_start", "End date is before the start date")


# --- medications -------------------------------------------------------------------------------------


@router.get("/medications", response_model=Page[MedicationRead])
def list_medications(
    person: ReadablePerson,
    session: SessionDep,
    status_: list[MedicationStatus] | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[MedicationRead]:
    rows = person_medications(session, person.id, status_)
    if q:
        needle = q.casefold()
        rows = [m for m in rows if needle in m.name.casefold() or needle in (m.pzn or "")]
    return Page(items=medication_reads(session, rows[offset : offset + limit]), total=len(rows))


@router.post("/medications", response_model=MedicationDetail, status_code=status.HTTP_201_CREATED)
def create_medication(body: MedicationCreate, user: CurrentUser, session: SessionDep) -> MedicationDetail:
    require_person_access(session, user, body.person_id, write=True)
    _check_pzn(body.pzn)
    _check_prescriber(session, body.prescriber_id)
    _check_dates(body.start_date, body.end_date)
    medication = Medication(person_id=body.person_id, source="manual")
    apply_fields(medication, body.model_dump(by_alias=False, exclude={"person_id", "schedule"}))
    session.add(medication)
    session.flush()
    if body.schedule is not None:
        set_schedule(session, medication, body.schedule, default_from=body.start_date)
    sync_supply(session, medication)
    session.commit()
    return medication_detail(session, medication)


@router.get("/medications/{medication_id}", response_model=MedicationDetail)
def get_medication(medication_id: str, user: CurrentUser, session: SessionDep) -> MedicationDetail:
    return medication_detail(session, _get(session, user, medication_id))


@router.patch("/medications/{medication_id}", response_model=MedicationDetail)
def update_medication(
    medication_id: str, body: MedicationUpdate, user: CurrentUser, session: SessionDep
) -> MedicationDetail:
    medication = _get(session, user, medication_id, write=True)
    fields = body.model_dump(exclude_unset=True, by_alias=False)
    if "name" in fields and fields["name"] is None:
        raise bad_request("name_required", "Name is required")
    if "status" in fields and fields["status"] is None:
        fields.pop("status")
    if "as_needed" in fields and fields["as_needed"] is None:
        fields.pop("as_needed")
    if "ingredients" in fields and fields["ingredients"] is None:
        fields["ingredients"] = []
    _check_pzn(fields.get("pzn"))
    _check_prescriber(session, fields.get("prescriber_id"))
    _check_dates(fields.get("start_date", medication.start_date), fields.get("end_date", medication.end_date))
    apply_fields(medication, fields)
    touch(medication)
    sync_supply(session, medication)
    session.commit()
    return medication_detail(session, medication)


@router.put("/medications/{medication_id}/schedule", response_model=MedicationDetail)
def put_schedule(medication_id: str, body: ScheduleInput, user: CurrentUser, session: SessionDep) -> MedicationDetail:
    """New schedule as prescribed (history kept: the previous one ends on ``validFrom``)."""
    medication = _get(session, user, medication_id, write=True)
    set_schedule(session, medication, body)
    touch(medication)
    sync_supply(session, medication)
    session.commit()
    return medication_detail(session, medication)


@router.delete("/medications/{medication_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_medication(medication_id: str, user: CurrentUser, session: SessionDep) -> None:
    medication = _get(session, user, medication_id, write=True)
    remove_supply(session, medication.id)
    session.delete(medication)
    session.commit()


# --- printable plan -----------------------------------------------------------------------------------


@router.get("/plan", response_model=MedicationPlanRead)
def get_plan(person: ReadablePerson, session: SessionDep) -> MedicationPlanRead:
    """Active medications grouped like a BMP (sections from the imported plan or Dauer/Bedarf)."""
    medications = person_medications(session, person.id, ["active"])
    sections: dict[str, PlanSection] = {}
    for medication in medications:
        if medication.bmp_section:
            key, title = f"bmp:{medication.bmp_section}", medication.bmp_section
        elif medication.as_needed:
            key, title = "as_needed", "Bedarfsmedikation"
        else:
            key, title = "regular", "Dauermedikation"
        schedule = medication.current_schedule
        structured = schedule is not None and schedule.kind == "structured"
        row = PlanRow(
            medication_id=medication.id,
            name=medication.name,
            ingredients=", ".join(
                " ".join(x for x in (i.get("name"), i.get("strength")) if x) for i in medication.ingredients
            )
            or None,
            strength=medication.strength,
            form=medication.form,
            morning=schedule.morning if structured and schedule else None,
            midday=schedule.midday if structured and schedule else None,
            evening=schedule.evening if structured and schedule else None,
            night=schedule.night if structured and schedule else None,
            dosage_text=schedule.text if schedule and not structured else None,
            weekday=schedule.weekday if schedule else None,
            unit=schedule.unit if schedule else None,
            instructions=medication.instructions,
            reason=medication.reason,
        )
        sections.setdefault(key, PlanSection(key=key, title=title, rows=[])).rows.append(row)
    order = sorted(sections.values(), key=lambda s: (s.key == "as_needed", s.key.startswith("bmp:"), s.title))
    return MedicationPlanRead(
        person=PlanPerson(id=person.id, display_name=person.display_name, birth_date=person.birth_date),
        generated_at=utcnow(),
        last_changed_at=last_changed_at(medications),
        sections=order,
    )


# --- ATC ---------------------------------------------------------------------------------------------


@router.get("/atc", response_model=list[AtcRead])
def search_atc(
    _user: CurrentUser,
    session: SessionDep,
    q: str = Query(min_length=1, max_length=100),
    limit: int = Query(20, ge=1, le=100),
) -> list[AtcRead]:
    """Autocomplete over the imported ATC-GM classification (code prefix or name)."""
    needle = q.strip()
    code_like = needle.upper().replace(" ", "")
    query = select(AtcCode).where(or_(AtcCode.code.startswith(code_like), AtcCode.name.ilike(f"%{needle}%")))
    rows = session.scalars(query.order_by(AtcCode.level.desc(), AtcCode.code).limit(limit))
    return [AtcRead.model_validate(r) for r in rows]


@router.get("/atc-status", response_model=AtcStatus)
def atc_status(_user: CurrentUser, session: SessionDep) -> AtcStatus:
    count = session.scalar(select(func.count()).select_from(AtcCode)) or 0
    version = session.scalar(select(AtcCode.source_version).limit(1)) if count else None
    return AtcStatus(count=count, source_version=version)


# --- PZN cache ---------------------------------------------------------------------------------------


def _pzn_read(entry) -> PznRead:
    return PznRead(
        pzn=entry.pzn,
        valid=is_valid_pzn(entry.pzn),
        name=entry.name,
        strength=entry.strength,
        form=entry.form,
        pack_size=entry.pack_size,
        pack_unit=entry.pack_unit,
        ingredients=[Ingredient.model_validate(i) for i in entry.ingredients or []],
        atc=entry.atc,
        source=entry.source,
        updated_at=entry.updated_at,
    )


@router.get("/pzn/{pzn}", response_model=PznRead)
def get_pzn_entry(pzn: str, _user: CurrentUser, session: SessionDep) -> PznRead:
    """Name of a PZN from the local cache (404 ``not_found`` = unknown, ask the user once)."""
    entry = get_pzn(session, pzn)
    if entry is None:
        raise not_found("pzn")
    return _pzn_read(entry)


@router.put("/pzn/{pzn}", response_model=PznRead)
def put_pzn_entry(pzn: str, body: PznUpsert, user: CurrentUser, session: SessionDep) -> PznRead:
    require_shared_write(session, user)
    _check_pzn(pzn)
    entry = upsert_pzn(
        session, pzn, source="manual", user_id=user.id, **body.model_dump(by_alias=False, exclude_none=True)
    )
    if entry is None:
        raise bad_request("invalid_pzn", "PZN has a wrong format")
    session.commit()
    return _pzn_read(entry)


# --- BMP ---------------------------------------------------------------------------------------------


@router.post("/bmp/parse", response_model=BmpParseResult)
def parse_bmp(body: BmpParseRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> BmpParseResult:
    """Parse the scanned DataMatrix code(s) of a Bundeseinheitlicher Medikationsplan (all pages of one plan).

    With ``createCapture`` and ``personId`` a complete plan becomes a capture (``medications.bmp``) for the
    review step; nothing is written to the medication list before the human applies it.
    """
    person = require_person_access(session, user, body.person_id, write=body.create_capture) if body.person_id else None
    try:
        plan = combine_pages(decode_payload(code.text, code.data_base64) for code in body.codes)
    except BmpError as exc:
        raise bad_request(exc.code, str(exc)) from exc
    cache = lookup_many(session, [m.pzn for m in plan.medications if m.pzn])
    result = BmpParseResult(plan=plan, resolved_names={k: v.name for k, v in cache.items()})
    if person is not None:
        name = " ".join(x for x in (plan.patient.given_name, plan.patient.family_name) if x) or None
        if name or plan.patient.birth_date:
            result.patient_matches = patient_matches(person, name, plan.patient.birth_date)
    if body.create_capture:
        if person is None:
            raise bad_request("person_required", "personId is required to create a capture")
        if not plan.complete:
            raise conflict("bmp_incomplete", "Not all pages of the plan were scanned", missing=plan.pages_missing)
        capture = Capture(
            person_id=person.id,
            module="medications",
            kind="medications.bmp",
            schema_version=1,
            payload_json=payload_from_plan(plan).model_dump(mode="json"),
            method="barcode",
            created_by=user.id,
        )
        session.add(capture)
        session.flush()
        run_checks(session, registry, user, capture)
        session.commit()
        result.capture_id = capture.id
    return result


@router.post("/bmp/merge-photo", response_model=CaptureRead)
def merge_photo(body: BmpMergeRequest, user: CurrentUser, session: SessionDep, registry: RegistryDep) -> CaptureRead:
    """Fill PZN-only lines of a BMP capture with names read from a plan photo capture (same person)."""
    bmp = session.get(Capture, body.bmp_capture_id)
    photo = session.get(Capture, body.photo_capture_id)
    if bmp is None or photo is None or bmp.kind != "medications.bmp" or photo.kind != "medications.plan_photo":
        raise not_found("capture")
    require_person_access(session, user, bmp.person_id, write=True)
    if photo.person_id != bmp.person_id:
        raise bad_request("capture_person_mismatch", "Captures belong to different persons")
    if bmp.status != "review" or photo.status not in ("review", "applied"):
        raise conflict("capture_not_in_review", "Captures must be in review")
    payload = BmpPayload.model_validate(bmp.payload_json)
    merge_photo_names(payload, PlanPhotoPayload.model_validate(photo.payload_json))
    bmp.payload_json = payload.model_dump(mode="json")
    run_checks(session, registry, user, bmp)
    if photo.status == "review":
        photo.status = "discarded"
    session.commit()
    return CaptureRead.model_validate(bmp)
