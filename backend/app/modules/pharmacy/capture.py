"""Capture schema ``pharmacy.package_photo``: a photo of a package read by the vision model (agent B runs the
extraction). OTC packs carry no expiry in their code, so the printed "Verw. bis 03/2027" comes from the
photo. ``apply`` creates the package (person or household) and teaches the PZN cache the name."""

from __future__ import annotations

from datetime import date
from typing import ClassVar

from pydantic import BaseModel
from sqlalchemy.orm import Session, object_session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.i18n import translator
from app.modules.medcommon.codes import is_valid_pzn, normalize_pzn
from app.modules.medcommon.expiry import add_months, last_day_of_month, parse_expiry_text
from app.modules.medcommon.pzn import get_pzn, upsert_pzn
from app.modules.pharmacy.models import PharmacyItem
from app.modules.pharmacy.service import sync_stock
from app.schemas import EntityRef

t = translator(__package__)
MAX_FUTURE_YEARS = 10


class PackagePhotoPayload(BaseModel):
    name: str | None = None
    pzn: str | None = None
    batch: str | None = None
    expiry_text: str | None = None  # verbatim as printed, e.g. "Verw. bis 03/2027"
    expiry: date | None = None
    expiry_precision: str | None = None  # day | month
    quantity: float | None = None
    unit: str | None = None
    strength: str | None = None
    form: str | None = None
    location: str | None = None
    household: bool = False
    name_from_cache: bool = False


class PackagePhotoSchema(CaptureSchema[PackagePhotoPayload]):
    kind: ClassVar[str] = "pharmacy.package_photo"
    module: ClassVar[str] = "pharmacy"
    document_kinds: ClassVar[list[str]] = ["photo"]
    payload_model = PackagePhotoPayload
    label: ClassVar[dict[str, str]] = {"de": "Packungsfoto", "en": "Package photo"}
    # core "value_in_text" check only for what is printed on the pack; the parsed expiry date, its precision,
    # location/household and the cache flag are not; name and batch have their own "verbatim" check
    verbatim_fields: ClassVar[frozenset[str] | None] = frozenset(
        {"pzn", "expiry_text", "quantity", "unit", "strength", "form"}
    )

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Das Foto zeigt eine Arzneimittelpackung. Lies wörtlich ab: Handelsname (name), Wirkstärke "
            "(strength), Darreichungsform (form), PZN (pzn, 7 oder 8 Ziffern nach 'PZN'), Charge/Ch.-B./Lot "
            "(batch), das Verfallsdatum genau wie gedruckt (expiry_text, z. B. 'Verw. bis 03/2027'), Packungsgröße "
            "(quantity) und Einheit (unit, z. B. 'Stück', 'ml'). Erfinde nichts; was nicht lesbar ist, bleibt leer."
        )

    def normalize(self, payload: PackagePhotoPayload, ctx: CaptureContext) -> PackagePhotoPayload:
        today = ctx.today or date.today()
        payload.pzn = normalize_pzn(payload.pzn) or (payload.pzn.strip() if payload.pzn else None)
        payload.name = payload.name.strip() if payload.name and payload.name.strip() else None
        if payload.expiry is None and payload.expiry_text:
            parsed = parse_expiry_text(payload.expiry_text, today)
            if parsed is not None:
                payload.expiry, payload.expiry_precision = parsed
        if payload.expiry is not None and payload.expiry_precision == "month":
            payload.expiry = last_day_of_month(payload.expiry.year, payload.expiry.month)
        elif payload.expiry is not None and payload.expiry_precision is None:
            payload.expiry_precision = "day"
        session = ctx.session or (object_session(ctx.user) if ctx.user is not None else None)
        if session is not None and payload.pzn and not payload.name:
            entry = get_pzn(session, payload.pzn)
            if entry is not None:
                payload.name, payload.name_from_cache = entry.name, True
                payload.strength = payload.strength or entry.strength
                payload.form = payload.form or entry.form
                payload.quantity = payload.quantity if payload.quantity is not None else entry.pack_size
                payload.unit = payload.unit or entry.pack_unit
        return payload

    def checks(self, payload: PackagePhotoPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        today = ctx.today or date.today()
        checks: list[CaptureCheck] = []
        text = ctx.document_text.full_text.casefold() if ctx.document_text else ""
        if not payload.name:
            checks.append(
                CaptureCheck(item="/name", rule="name_required", status="fail", message=t("checks.name_missing", lang))
            )
        elif text and not payload.name_from_cache:
            found = payload.name.casefold() in text
            checks.append(
                CaptureCheck(
                    item="/name",
                    rule="verbatim",
                    status="ok" if found else "warn",
                    message=t("checks.verbatim_ok" if found else "checks.verbatim_missing", lang),
                )
            )
        if payload.pzn:
            ok = is_valid_pzn(payload.pzn)
            checks.append(
                CaptureCheck(
                    item="/pzn",
                    rule="pzn_check_digit",
                    status="ok" if ok else "fail",
                    message=t("checks.pzn_ok" if ok else "checks.pzn_bad", lang),
                )
            )
        if payload.expiry is None:
            checks.append(
                CaptureCheck(
                    item="/expiry", rule="expiry_present", status="warn", message=t("checks.expiry_missing", lang)
                )
            )
        elif payload.expiry < today:
            checks.append(
                CaptureCheck(item="/expiry", rule="plausible", status="warn", message=t("checks.expiry_past", lang))
            )
        elif payload.expiry > add_months(today, 12 * MAX_FUTURE_YEARS):
            checks.append(
                CaptureCheck(item="/expiry", rule="plausible", status="fail", message=t("checks.expiry_far", lang))
            )
        else:
            checks.append(
                CaptureCheck(item="/expiry", rule="plausible", status="ok", message=t("checks.expiry_ok", lang))
            )
        if payload.batch and text:
            found = payload.batch.casefold() in text
            checks.append(
                CaptureCheck(
                    item="/batch",
                    rule="verbatim",
                    status="ok" if found else "warn",
                    message=t("checks.verbatim_ok" if found else "checks.verbatim_missing", lang),
                )
            )
        return checks

    def apply(self, payload: PackagePhotoPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        if not payload.name:
            return []
        item = PharmacyItem(
            person_id=None if payload.household else ctx.person_id,
            name=payload.name[:300],
            pzn=payload.pzn if payload.pzn and is_valid_pzn(payload.pzn) else None,
            batch=(payload.batch or None) and payload.batch[:40],
            expiry=payload.expiry,
            expiry_precision=payload.expiry_precision if payload.expiry else None,
            quantity=payload.quantity,
            unit=(payload.unit or "Stück")[:40],
            strength=payload.strength,
            form=payload.form,
            location=payload.location,
            status="in_stock",
            source="photo",
            document_id=ctx.document_id,
        )
        session.add(item)
        session.flush()
        if item.pzn and not payload.name_from_cache:
            upsert_pzn(
                session,
                item.pzn,
                source="package_photo",
                user_id=ctx.user.id if ctx.user is not None else None,
                name=payload.name,
                strength=payload.strength,
                form=payload.form,
                pack_size=payload.quantity,
                pack_unit=payload.unit,
            )
        sync_stock(session, [item.medication_id])
        return [EntityRef(type="pharmacy_item", id=item.id, label=item.name)]
