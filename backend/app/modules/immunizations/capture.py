"""Capture schema ``immunizations.impfbuch_page``: entries from a photo of a vaccination booklet page.

Vaccine names stay as written; the catalog maps trade names to target diseases (``normalize``). If a name
is unknown, targets printed on the page ("Tetanus, Diphtherie") are mapped via catalog aliases; otherwise
the reviewer chooses. Nothing is inferred beyond the catalog.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.documents.models import Document
from app.core.providers.models import Provider
from app.errors import bad_request
from app.i18n import translator
from app.modules.immunizations import service
from app.modules.immunizations.catalog import current_catalog
from app.modules.immunizations.models import Immunization
from app.schemas import EntityRef

t = translator(__package__)
_SPLIT = re.compile(r"[,;/+]|\bund\b|\band\b", re.IGNORECASE)


def parse_german_date(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        for fmt in ("%d.%m.%Y", "%d.%m.%y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return value


class ImpfbuchEntry(BaseModel):
    administered_on: date | None = Field(default=None, description="Date of the vaccination as written")
    vaccine_name: str = Field(min_length=1, max_length=200, description="Trade name exactly as written/on the label")
    batch: str | None = Field(default=None, max_length=80, description="Ch.-B. / batch number as written")
    provider_text: str | None = Field(default=None, max_length=200, description="Doctor/stamp as written")
    provider_id: str | None = Field(default=None, description="Chosen provider (set by the reviewer)")
    dose_number: int | None = Field(default=None, ge=1, le=20)
    targets_text: str | None = Field(default=None, max_length=200, description="Diseases as printed ('gegen ...')")
    product_id: str | None = Field(default=None, description="Catalog product (filled by normalize)")
    targets: list[str] = Field(default_factory=list, description="Target disease ids (filled by normalize/reviewer)")
    include: bool = True

    _d = field_validator("administered_on", mode="before")(parse_german_date)


class ImpfbuchPayload(BaseModel):
    entries: list[ImpfbuchEntry] = Field(default_factory=list)


def _squash(text: str | None) -> str | None:
    if text is None:
        return None
    return " ".join(text.split()) or None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


class ImpfbuchPageSchema(CaptureSchema[ImpfbuchPayload]):
    kind: ClassVar[str] = "immunizations.impfbuch_page"
    module: ClassVar[str] = "immunizations"
    document_kinds: ClassVar[list[str]] = ["vaccination_record", "photo", "other"]
    payload_model = ImpfbuchPayload
    label: ClassVar[dict[str, str]] = {"de": "Impfbuch-Seite", "en": "Vaccination booklet page"}
    # core "value_in_text" check: catalog ids (product_id, targets) and the provider choice are never printed;
    # vaccine_name and batch have their own "verbatim" check
    verbatim_exclude: ClassVar[frozenset[str]] = frozenset(
        {"provider_id", "product_id", "targets", "vaccine_name", "batch"}
    )

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Lies alle Impfungen dieser Impfbuch-Seite zeilenweise aus: Datum (administered_on), Impfstoff bzw. "
            "Handelsname genau wie geschrieben oder auf dem Etikett (vaccine_name), Chargennummer Ch.-B. (batch), "
            "Arzt oder Stempel (provider_text), Dosisnummer falls angegeben (dose_number) und die gedruckten "
            "Krankheiten, falls vorhanden (targets_text). Erfinde nichts, ergänze keine Krankheiten, die nicht "
            "gedruckt sind; unleserliche Angaben bleiben null."
        )

    def normalize(self, payload: ImpfbuchPayload, ctx: CaptureContext) -> ImpfbuchPayload:
        catalog = current_catalog()
        for entry in payload.entries:
            entry.vaccine_name = _squash(entry.vaccine_name) or entry.vaccine_name
            entry.batch = _squash(entry.batch)
            entry.provider_text = _squash(entry.provider_text)
            entry.targets_text = _squash(entry.targets_text)
            if not catalog.loaded:
                continue
            if entry.product_id is None:
                product = catalog.match_product(entry.vaccine_name)
                if product is not None:
                    entry.product_id = product.id
                    if not entry.targets:
                        entry.targets = list(product.targets)
            if not entry.targets and entry.targets_text:
                found = [catalog.match_target(part) for part in _SPLIT.split(entry.targets_text) if part.strip()]
                entry.targets = list(dict.fromkeys(target.id for target in found if target is not None))
            entry.targets = [x for x in dict.fromkeys(entry.targets) if x in catalog.targets]
        return payload

    def checks(self, payload: ImpfbuchPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        today = ctx.today or date.today()
        text = _norm(ctx.document_text.full_text) if ctx.document_text else ""
        checks: list[CaptureCheck] = []
        if not payload.entries:
            checks.append(CaptureCheck(rule="not_empty", status="warn", message=t("capture.empty", lang)))
        for index, entry in enumerate(payload.entries):
            pointer = f"/entries/{index}"
            if entry.administered_on is None:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/administered_on",
                        rule="date_present",
                        status="fail",
                        message=t("capture.date_missing", lang),
                    )
                )
            else:
                future = entry.administered_on > today
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/administered_on",
                        rule="date_not_future",
                        status="fail" if future else "ok",
                        message=t("capture.date_future" if future else "capture.date_ok", lang),
                    )
                )
            if entry.product_id:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/vaccine_name", rule="mapped", status="ok", message=t("capture.mapped", lang)
                    )
                )
            else:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/vaccine_name",
                        rule="mapped",
                        status="warn",
                        message=t("capture.not_mapped", lang),
                    )
                )
            if not entry.targets:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/targets",
                        rule="targets_present",
                        status="warn",
                        message=t("capture.no_targets", lang),
                    )
                )
            if text:
                for field in ("vaccine_name", "batch"):
                    value = getattr(entry, field)
                    if not value:
                        continue
                    found = _norm(value) in text
                    checks.append(
                        CaptureCheck(
                            item=f"{pointer}/{field}",
                            rule="verbatim",
                            status="ok" if found else "warn",
                            message=t("capture.verbatim_ok" if found else "capture.verbatim_missing", lang),
                        )
                    )
        return checks

    def apply(self, payload: ImpfbuchPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        document_id = None
        if ctx.document_id:
            document = session.get(Document, ctx.document_id)
            if document is not None and document.person_id == ctx.person_id:
                document_id = document.id
        existing = list(session.scalars(select(Immunization).where(Immunization.person_id == ctx.person_id)))
        catalog = service.catalog_for(session)
        refs: list[EntityRef] = []
        for entry in payload.entries:
            if not entry.include:
                continue
            if entry.administered_on is None:
                raise bad_request("missing_date", "Every included entry needs a date")
            duplicate = next(
                (
                    r
                    for r in existing
                    if r.administered_on == entry.administered_on and _norm(r.vaccine_name) == _norm(entry.vaccine_name)
                ),
                None,
            )
            row = duplicate
            if row is None:
                product_id, targets = service.resolve_product_and_targets(
                    catalog, entry.vaccine_name, entry.product_id, entry.targets or None
                )
                provider_id = (
                    entry.provider_id if entry.provider_id and session.get(Provider, entry.provider_id) else None
                )
                row = Immunization(
                    person_id=ctx.person_id,
                    administered_on=entry.administered_on,
                    vaccine_name=entry.vaccine_name,
                    product_id=product_id,
                    targets=targets,
                    batch=entry.batch,
                    dose_number=entry.dose_number,
                    provider_id=provider_id,
                    provider_text=None if provider_id else entry.provider_text,
                    origin="capture",
                )
                session.add(row)
                session.flush()
                existing.append(row)
            if document_id:
                service.link_source(session, row, document_id, ctx.user.id if ctx.user else None)
            refs.append(EntityRef(type="immunization", id=row.id, label=row.vaccine_name))
        return refs
