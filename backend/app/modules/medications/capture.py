"""Capture schemas ("Erfassen und Prüfen") of the medications module.

* ``medications.bmp``         from the BMP barcode (deterministic, method ``barcode``). Names that the plan
                              only carries as PZN come from the local PZN cache, are typed once by the user
                              or come from the plan photo (merge endpoint).
* ``medications.plan_photo``  vision reading of a printed plan (document kind ``medication_plan``); the AI
                              extraction itself is run by the capture core (agent B).

``apply`` creates or updates medications with their schedule; it only runs on the human's click.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.persons.models import Person
from app.i18n import translator
from app.modules.medcommon.codes import is_valid_pzn, normalize_pzn
from app.modules.medcommon.pzn import lookup_many, upsert_pzn
from app.modules.medcommon.units import bmp_unit_text
from app.modules.medications.bmp import AS_NEEDED_SECTION, BmpPlan
from app.modules.medications.models import Medication
from app.modules.medications.schemas import ScheduleInput
from app.modules.medications.service import apply_fields, same_schedule, set_schedule, sync_supply, touch
from app.schemas import EntityRef

t = translator(__package__)
NameSource = Literal["plan", "pzn_cache", "user", "photo"]
_DOSE_OK = re.compile(r"^[0-9 ,./½¼¾⅓⅔⅛\-]{0,16}$")


class CaptureIngredient(BaseModel):
    name: str
    strength: str | None = None


class CaptureItem(BaseModel):
    """One medication line under review. ``action``: create a new medication, update ``match_medication_id``
    (schedule change) or skip the line."""

    include: bool = True
    action: Literal["create", "update", "skip"] = "create"
    match_medication_id: str | None = None
    match_checked: bool = False
    page: int | None = None
    section_code: str | None = None
    section_title: str | None = None
    pzn: str | None = None
    name: str | None = None
    name_source: NameSource | None = None
    form: str | None = None
    form_code: str | None = None
    strength: str | None = None
    ingredients: list[CaptureIngredient] = Field(default_factory=list)
    morning: str | None = None
    midday: str | None = None
    evening: str | None = None
    night: str | None = None
    dosage_text: str | None = None
    weekday: int | None = None
    unit: str | None = None
    unit_code: str | None = None
    instructions: str | None = None
    reason: str | None = None
    note: str | None = None
    as_needed: bool = False


class BmpPayload(BaseModel):
    instance_id: str
    version: str | None = None
    printed_at: datetime | None = None
    author_name: str | None = None
    patient_name: str | None = None
    patient_birth_date: date | None = None
    pages_missing: list[int] = Field(default_factory=list)
    allergies_text: str | None = None  # O/@ai - shown only, recorded in the allergies module by the user
    notes: list[str] = Field(default_factory=list)  # free text lines (X, R)
    items: list[CaptureItem] = Field(default_factory=list)


class PlanPhotoPayload(BaseModel):
    printed_at: date | None = None
    author_name: str | None = None
    items: list[CaptureItem] = Field(default_factory=list)


def payload_from_plan(plan: BmpPlan) -> BmpPayload:
    patient = plan.patient
    name = " ".join(x for x in (patient.given_name, patient.family_name) if x) or None
    items: list[CaptureItem] = []
    notes: list[str] = []
    for item in (i for s in plan.sections for i in s.items):
        if item.kind != "medication":
            notes.append(" – ".join(x for x in (item.section_title, item.text, item.note) if x))
            continue
        items.append(
            CaptureItem(
                page=item.page,
                section_code=item.section_code,
                section_title=item.section_title,
                pzn=item.pzn,
                name=item.name,
                name_source="plan" if item.name else None,
                form=item.form,
                form_code=item.form_code,
                strength=item.ingredients[0].strength if len(item.ingredients) == 1 else None,
                ingredients=[CaptureIngredient(name=i.name, strength=i.strength) for i in item.ingredients],
                morning=item.morning,
                midday=item.midday,
                evening=item.evening,
                night=item.night,
                dosage_text=item.dosage_text,
                weekday=item.weekday,
                unit=item.unit,
                unit_code=item.unit_code,
                instructions=item.instructions,
                reason=item.reason,
                note=item.note,
                as_needed=item.as_needed,
            )
        )
    return BmpPayload(
        instance_id=plan.instance_id,
        version=plan.version,
        printed_at=plan.author.printed_at,
        author_name=plan.author.name,
        patient_name=name,
        patient_birth_date=patient.birth_date,
        pages_missing=plan.pages_missing,
        allergies_text=plan.parameters.allergies if plan.parameters else None,
        notes=[n for n in notes if n],
        items=items,
    )


def _session(ctx: CaptureContext) -> Session | None:
    """The context's session (read-only use for cache lookups and matching); the user's for hand-built contexts."""
    if ctx.session is not None:
        return ctx.session
    return object_session(ctx.user) if ctx.user is not None else None


def _normalize_items(items: list[CaptureItem], ctx: CaptureContext) -> list[CaptureItem]:
    session = _session(ctx)
    for item in items:
        item.pzn = normalize_pzn(item.pzn) or (item.pzn.strip() if item.pzn and item.pzn.strip() else None)
        item.name = item.name.strip() if item.name and item.name.strip() else None
        if item.name and item.name_source is None:
            item.name_source = "user"
        if not item.unit and item.unit_code:
            item.unit = bmp_unit_text(item.unit_code)
        if item.section_code == AS_NEEDED_SECTION:
            item.as_needed = True
        if not item.strength and len(item.ingredients) == 1:
            item.strength = item.ingredients[0].strength
        if not item.include:
            item.action = "skip"
        elif item.action == "skip":
            item.include = False
    if session is None:
        return items
    cache = lookup_many(session, [i.pzn for i in items if i.pzn])
    for item in items:
        entry = cache.get(item.pzn or "")
        if entry is not None and not item.name:
            item.name, item.name_source = entry.name, "pzn_cache"
            item.form = item.form or entry.form
            item.strength = item.strength or entry.strength
    existing = list(
        session.scalars(select(Medication).where(Medication.person_id == ctx.person_id, Medication.status != "stopped"))
    )
    for item in items:
        if item.match_checked or item.action == "skip":
            continue
        item.match_checked = True
        match = next(
            (
                m
                for m in existing
                if (item.pzn and m.pzn == item.pzn) or (item.name and m.name.casefold() == item.name.casefold())
            ),
            None,
        )
        if match is not None:
            item.action, item.match_medication_id = "update", match.id
    return items


def _item_checks(items: list[CaptureItem], ctx: CaptureContext) -> list[CaptureCheck]:
    checks: list[CaptureCheck] = []
    lang = ctx.lang
    text = ctx.document_text.full_text.casefold() if ctx.document_text else ""
    session = _session(ctx)
    for index, item in enumerate(items):
        pointer = f"/items/{index}"
        if item.action == "skip":
            continue
        if item.pzn:
            ok = is_valid_pzn(item.pzn)
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/pzn",
                    rule="pzn_check_digit",
                    status="ok" if ok else "fail",
                    message=t("checks.pzn_ok" if ok else "checks.pzn_bad", lang),
                )
            )
        if not item.name:
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/name", rule="name_required", status="fail", message=t("checks.name_missing", lang)
                )
            )
        elif item.name_source == "pzn_cache":
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/name", rule="mapped", status="ok", message=t("checks.name_from_cache", lang)
                )
            )
        elif text and item.name_source in ("photo", "plan") and ctx.document_text is not None:
            found = item.name.casefold() in text
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/name",
                    rule="verbatim",
                    status="ok" if found else "warn",
                    message=t("checks.verbatim_ok" if found else "checks.verbatim_missing", lang),
                )
            )
        doses = [item.morning, item.midday, item.evening, item.night]
        if any(d and not _DOSE_OK.match(d) for d in doses):
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/morning", rule="plausible", status="fail", message=t("checks.dose_format", lang)
                )
            )
        if item.action == "update":
            valid = (
                session is not None
                and item.match_medication_id is not None
                and (
                    (m := session.get(Medication, item.match_medication_id)) is not None
                    and m.person_id == ctx.person_id
                )
            )
            checks.append(
                CaptureCheck(
                    item=f"{pointer}/match_medication_id",
                    rule="mapped",
                    status="ok" if valid else "fail",
                    message=t("checks.match_ok" if valid else "checks.match_missing", lang),
                )
            )
    if not any(i.action != "skip" for i in items):
        checks.append(CaptureCheck(rule="items", status="warn", message=t("checks.no_items", lang)))
    return checks


def _schedule_input(item: CaptureItem, valid_from: date | None) -> ScheduleInput | None:
    if item.dosage_text and not any((item.morning, item.midday, item.evening, item.night)):
        return ScheduleInput(kind="text", text=item.dosage_text[:300], unit=item.unit, unit_code=item.unit_code)
    if any((item.morning, item.midday, item.evening, item.night)):
        return ScheduleInput(
            kind="structured",
            morning=item.morning,
            midday=item.midday,
            evening=item.evening,
            night=item.night,
            unit=item.unit,
            unit_code=item.unit_code,
            weekday=item.weekday,
            valid_from=valid_from,
        )
    return None


def apply_items(
    session: Session,
    ctx: CaptureContext,
    items: list[CaptureItem],
    *,
    source: str,
    valid_from: date | None,
    bmp_instance: str | None = None,
    document_id: str | None = None,
) -> list[EntityRef]:
    refs: list[EntityRef] = []
    user_id = ctx.user.id if ctx.user is not None else None
    for item in items:
        if item.action == "skip" or not item.include or not item.name:
            continue
        fields: dict[str, Any] = {
            "name": item.name[:300],
            "ingredients": [i.model_dump() for i in item.ingredients],
            "strength": item.strength,
            "form": item.form,
            "form_code": item.form_code,
            "pzn": item.pzn,
            "reason": item.reason,
            "instructions": " · ".join(x for x in (item.instructions, item.note) if x) or None,
            "as_needed": item.as_needed,
            "bmp_section": item.section_title,
        }
        medication: Medication | None = None
        if item.action == "update" and item.match_medication_id:
            medication = session.get(Medication, item.match_medication_id)
            if medication is None or medication.person_id != ctx.person_id:
                medication = None
        if medication is None:
            medication = Medication(person_id=ctx.person_id, status="active", source=source)
            session.add(medication)
            apply_fields(medication, fields)
        else:
            apply_fields(medication, {k: v for k, v in fields.items() if v not in (None, [], "")})
            medication.status = "active"
            touch(medication)
        medication.bmp_instance = bmp_instance or medication.bmp_instance
        medication.document_id = document_id or medication.document_id
        session.flush()
        schedule = _schedule_input(item, valid_from)
        if schedule is not None and not same_schedule(medication.current_schedule, schedule):
            set_schedule(session, medication, schedule, default_from=valid_from)
        sync_supply(session, medication)
        if item.pzn and is_valid_pzn(item.pzn) and item.name_source in ("user", "photo", "plan"):
            upsert_pzn(
                session,
                item.pzn,
                source="bmp" if source == "bmp" else "plan_photo",
                user_id=user_id,
                overwrite=item.name_source != "plan",
                name=item.name,
                form=item.form,
                strength=item.strength,
                ingredients=[i.model_dump() for i in item.ingredients],
            )
        refs.append(EntityRef(type="medication", id=medication.id, label=medication.name))
    return refs


# core "value_in_text" check: only columns printed on a plan. Not: review bookkeeping (action, match_*, page,
# name_source), codes (section_code, form_code, unit_code, weekday) and the name (own "verbatim" check).
PRINTED_FIELDS = frozenset(
    {
        "pzn",
        "strength",
        "form",
        "morning",
        "midday",
        "evening",
        "night",
        "dosage_text",
        "unit",
        "instructions",
        "reason",
        "section_title",
        "author_name",
        "printed_at",
    }
)


class BmpCaptureSchema(CaptureSchema[BmpPayload]):
    kind: ClassVar[str] = "medications.bmp"
    module: ClassVar[str] = "medications"
    document_kinds: ClassVar[list[str]] = []
    payload_model = BmpPayload
    label: ClassVar[dict[str, str]] = {"de": "Medikationsplan (Barcode)", "en": "Medication plan (barcode)"}
    verbatim_fields: ClassVar[frozenset[str] | None] = PRINTED_FIELDS

    def normalize(self, payload: BmpPayload, ctx: CaptureContext) -> BmpPayload:
        payload.items = _normalize_items(payload.items, ctx)
        return payload

    def checks(self, payload: BmpPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        checks: list[CaptureCheck] = []
        lang = ctx.lang
        if payload.pages_missing:
            pages = ", ".join(str(p) for p in payload.pages_missing)
            checks.append(
                CaptureCheck(rule="pages_complete", status="fail", message=t("checks.pages_missing", lang, pages=pages))
            )
        else:
            checks.append(CaptureCheck(rule="pages_complete", status="ok", message=t("checks.pages_ok", lang)))
        session = _session(ctx)
        person = session.get(Person, ctx.person_id) if session is not None else None
        if person is not None and (payload.patient_birth_date or payload.patient_name):
            matches = patient_matches(person, payload.patient_name, payload.patient_birth_date)
            checks.append(
                CaptureCheck(
                    rule="patient_matches",
                    status="ok" if matches else "warn",
                    message=t("checks.patient_ok" if matches else "checks.patient_other", lang),
                )
            )
        return checks + _item_checks(payload.items, ctx)

    def apply(self, payload: BmpPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        valid_from = payload.printed_at.date() if payload.printed_at else None
        return apply_items(
            session, ctx, payload.items, source="bmp", valid_from=valid_from, bmp_instance=payload.instance_id
        )


class PlanPhotoSchema(CaptureSchema[PlanPhotoPayload]):
    kind: ClassVar[str] = "medications.plan_photo"
    module: ClassVar[str] = "medications"
    document_kinds: ClassVar[list[str]] = ["medication_plan"]
    payload_model = PlanPhotoPayload
    label: ClassVar[dict[str, str]] = {"de": "Medikationsplan (Foto)", "en": "Medication plan (photo)"}
    verbatim_fields: ClassVar[frozenset[str] | None] = PRINTED_FIELDS

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Das Bild zeigt einen gedruckten Medikationsplan (Bundeseinheitlicher Medikationsplan oder ähnlich). "
            "Übertrage jede Zeile der Medikamententabelle wörtlich: Handelsname bzw. Wirkstoff (name), Wirkstoffe "
            "mit Stärke (ingredients), Stärke (strength), Form (form), PZN falls gedruckt (pzn), die Spalten "
            "morgens/mittags/abends/zur Nacht genau wie gedruckt (morning, midday, evening, night, z. B. '1', "
            "'1/2', '0'), freie Dosierangaben (dosage_text), Einheit (unit), Hinweise (instructions), Grund "
            "(reason) und die Zwischenüberschrift (section_title, z. B. 'Bedarfsmedikation'). Datum des Ausdrucks "
            "als printed_at. Erfinde nichts, rechne nichts um, ergänze keine Dosierungen; leere Felder bleiben leer."
        )

    def normalize(self, payload: PlanPhotoPayload, ctx: CaptureContext) -> PlanPhotoPayload:
        for item in payload.items:
            if item.name and item.name_source is None:
                item.name_source = "photo"
            if item.section_title and "bedarf" in item.section_title.casefold():
                item.as_needed = True
        payload.items = _normalize_items(payload.items, ctx)
        return payload

    def checks(self, payload: PlanPhotoPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        checks = _item_checks(payload.items, ctx)
        today = ctx.today or date.today()
        if payload.printed_at and payload.printed_at > today:
            checks.append(
                CaptureCheck(
                    item="/printed_at", rule="date_not_future", status="fail", message=t("checks.date_future", ctx.lang)
                )
            )
        return checks

    def apply(self, payload: PlanPhotoPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        return apply_items(
            session, ctx, payload.items, source="plan_photo", valid_from=payload.printed_at, document_id=ctx.document_id
        )


def patient_matches(person: Person, patient_name: str | None, birth_date: date | None) -> bool:
    """Plausibility only: the plan's birth date equals the person's (if both known) and the family name of the
    plan appears in the person's display name."""
    if birth_date and person.birth_date and birth_date != person.birth_date:
        return False
    if patient_name:
        family = patient_name.split()[-1].casefold()
        if family and family not in person.display_name.casefold():
            return bool(birth_date and person.birth_date and birth_date == person.birth_date)
    return True


def merge_photo_names(bmp: BmpPayload, photo: PlanPhotoPayload) -> int:
    """Fill names missing in a BMP capture from a plan-photo capture: match by PZN, else by position among the
    medication lines (only when both have the same number of lines). Returns the number of filled names."""
    filled = 0
    by_pzn = {normalize_pzn(i.pzn): i for i in photo.items if normalize_pzn(i.pzn)}
    same_length = len(photo.items) == len(bmp.items)
    for index, item in enumerate(bmp.items):
        if item.name:
            continue
        source = by_pzn.get(item.pzn) if item.pzn else None
        if source is None and same_length:
            source = photo.items[index]
        if source is not None and source.name:
            item.name, item.name_source = source.name, "photo"
            item.strength = item.strength or source.strength
            item.form = item.form or source.form
            filled += 1
    return filled
