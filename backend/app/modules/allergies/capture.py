"""Capture schema ``allergies.allergiepass``: entries from a photo of an Allergiepass, as printed.

No inference: the category is only filled when printed or chosen by the reviewer; on apply a still empty
category becomes "other". Verification is always "allergy_pass" (that is what the source is).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.documents.models import Document
from app.core.providers.models import Provider
from app.i18n import translator
from app.modules.allergies import service
from app.modules.allergies.models import Allergy
from app.schemas import EntityRef

t = translator(__package__)


def parse_german_date(value: Any) -> Any:
    """Accept ``12.03.2026`` / ``12.03.26`` in addition to ISO dates."""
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


class AllergiepassEntry(BaseModel):
    substance: str = Field(min_length=1, max_length=200, description="Allergen/substance exactly as printed")
    category: Literal["medication", "food", "environment", "other"] | None = Field(
        default=None, description="Only if printed or chosen by the reviewer; never guessed"
    )
    reaction: str | None = Field(default=None, description="Reaction as printed")
    severity: str | None = Field(default=None, max_length=80, description="Severity as printed")
    test_text: str | None = Field(
        default=None, max_length=200, description="Test as printed, e.g. 'Prick-Test positiv'"
    )
    recorded_on: date | None = Field(default=None, description="Date of the entry as printed")
    include: bool = Field(default=True, description="Reviewer switch: apply this entry")

    _d = field_validator("recorded_on", mode="before")(parse_german_date)


class AllergiepassPayload(BaseModel):
    issued_on: date | None = Field(default=None, description="Issue date of the pass as printed")
    issuer: str | None = Field(default=None, max_length=200, description="Issuing physician/practice as printed")
    provider_id: str | None = Field(default=None, description="Chosen provider (set by the reviewer)")
    entries: list[AllergiepassEntry] = Field(default_factory=list)

    _d = field_validator("issued_on", mode="before")(parse_german_date)


def _squash(text: str | None) -> str | None:
    if text is None:
        return None
    return " ".join(text.split()) or None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


class AllergiepassSchema(CaptureSchema[AllergiepassPayload]):
    kind: ClassVar[str] = "allergies.allergiepass"
    module: ClassVar[str] = "allergies"
    document_kinds: ClassVar[list[str]] = ["allergy_pass", "photo", "other"]
    payload_model = AllergiepassPayload
    label: ClassVar[dict[str, str]] = {"de": "Allergiepass", "en": "Allergy passport"}
    # core "value_in_text" check: not for the reviewer's provider choice; substance has its own "verbatim" check
    verbatim_exclude: ClassVar[frozenset[str]] = frozenset({"provider_id", "substance"})

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Extrahiere aus dem Foto des Allergiepasses alle eingetragenen Allergene genau so, wie sie gedruckt "
            "oder geschrieben sind: Substanz (substance), Reaktion (reaction), Schweregrad (severity), Testangabe "
            "(test_text), Datum des Eintrags (recorded_on), Ausstellungsdatum (issued_on) und ausstellende "
            "Praxis (issuer). Setze category nur, wenn die Kategorie ausdrücklich angegeben ist. Erfinde nichts, "
            "leite nichts ab, keine Kreuzreaktionen. Fehlende Angaben bleiben null."
        )

    def normalize(self, payload: AllergiepassPayload, ctx: CaptureContext) -> AllergiepassPayload:
        payload.issuer = _squash(payload.issuer)
        for entry in payload.entries:
            entry.substance = _squash(entry.substance) or entry.substance.strip()
            entry.reaction = _squash(entry.reaction)
            entry.severity = _squash(entry.severity)
            entry.test_text = _squash(entry.test_text)
        return payload

    def checks(self, payload: AllergiepassPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        today = ctx.today or date.today()
        text = _norm(ctx.document_text.full_text) if ctx.document_text else ""
        checks: list[CaptureCheck] = []
        if not payload.entries:
            checks.append(CaptureCheck(rule="not_empty", status="warn", message=t("capture.empty", lang)))
        if payload.issued_on:
            future = payload.issued_on > today
            checks.append(
                CaptureCheck(
                    item="/issued_on",
                    rule="date_not_future",
                    status="fail" if future else "ok",
                    message=t("capture.date_future" if future else "capture.date_ok", lang),
                )
            )
        for index, entry in enumerate(payload.entries):
            pointer = f"/entries/{index}"
            if text:
                found = _norm(entry.substance) in text
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/substance",
                        rule="verbatim",
                        status="ok" if found else "warn",
                        message=t("capture.verbatim_ok" if found else "capture.verbatim_missing", lang),
                    )
                )
            if entry.category is None:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/category",
                        rule="category_present",
                        status="warn",
                        message=t("capture.category_missing", lang),
                    )
                )
            if entry.recorded_on:
                future = entry.recorded_on > today
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/recorded_on",
                        rule="date_not_future",
                        status="fail" if future else "ok",
                        message=t("capture.date_future" if future else "capture.date_ok", lang),
                    )
                )
        return checks

    def apply(self, payload: AllergiepassPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        provider_id = None
        provider_text = payload.issuer
        if payload.provider_id and session.get(Provider, payload.provider_id) is not None:
            provider_id, provider_text = payload.provider_id, None
        elif payload.issuer:
            wanted = payload.issuer.casefold()
            match = next((p for p in session.scalars(select(Provider)) if p.name.casefold() == wanted), None)
            if match is not None:
                provider_id, provider_text = match.id, None
        document_id = None
        if ctx.document_id:
            document = session.get(Document, ctx.document_id)
            if document is not None and document.person_id == ctx.person_id:
                document_id = document.id
        existing = list(session.scalars(select(Allergy).where(Allergy.person_id == ctx.person_id)))
        refs: list[EntityRef] = []
        for entry in payload.entries:
            if not entry.include:
                continue
            duplicate = next((a for a in existing if _norm(a.substance) == _norm(entry.substance)), None)
            note = entry.test_text
            allergy = duplicate or Allergy(
                person_id=ctx.person_id,
                substance=entry.substance,
                category=entry.category or "other",
                reaction=entry.reaction,
                severity=entry.severity,
                verification="allergy_pass",
                status="active",
                recorded_on=entry.recorded_on or payload.issued_on,
                provider_id=provider_id,
                provider_text=provider_text,
                note=note,
                origin="capture",
            )
            if duplicate is None:
                session.add(allergy)
                session.flush()
                existing.append(allergy)
            if document_id:
                service.link_source(session, allergy, document_id, ctx.user.id if ctx.user else None)
            refs.append(EntityRef(type="allergy", id=allergy.id, label=allergy.substance))
        return refs
