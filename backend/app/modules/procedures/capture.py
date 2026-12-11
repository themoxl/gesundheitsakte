"""Capture schema ``procedures.befund``: one examination from a report letter (Befundbrief), verbatim.

The findings summary is copied word for word ("Beurteilung"); nothing is evaluated or shortened. Without
a printed examination date the capture cannot be applied (the date is never invented).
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
from app.errors import bad_request
from app.i18n import translator
from app.modules.procedures import service
from app.modules.procedures.models import Procedure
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


class BefundPayload(BaseModel):
    kind: Literal["mri", "ct", "xray", "ultrasound", "endoscopy", "surgery", "function_test", "other"] | None = Field(
        default=None, description="Type of examination, only if clearly stated"
    )
    title: str | None = Field(default=None, max_length=300, description="Examination as printed, e.g. 'MRT Schädel'")
    performed_on: date | None = Field(default=None, description="Examination date as printed")
    body_region: str | None = Field(default=None, max_length=200, description="Body region as printed")
    provider_name: str | None = Field(default=None, max_length=200, description="Practice/clinic as printed")
    provider_id: str | None = Field(default=None, description="Chosen provider (set by the reviewer)")
    indication: str | None = Field(default=None, description="Question/indication ('Fragestellung') as printed")
    findings_summary: str | None = Field(default=None, description="Summary ('Beurteilung') copied word for word")

    _d = field_validator("performed_on", mode="before")(parse_german_date)


def _squash(text: str | None) -> str | None:
    if text is None:
        return None
    return " ".join(text.split()) or None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


class BefundSchema(CaptureSchema[BefundPayload]):
    kind: ClassVar[str] = "procedures.befund"
    module: ClassVar[str] = "procedures"
    document_kinds: ClassVar[list[str]] = ["imaging_report", "examination_report", "letter", "other"]
    payload_model = BefundPayload
    label: ClassVar[dict[str, str]] = {"de": "Befundbrief", "en": "Examination report"}
    # core "value_in_text" check: not for the reviewer's provider choice; title and findings_summary have their
    # own "verbatim" check below
    verbatim_exclude: ClassVar[frozenset[str]] = frozenset({"provider_id", "title", "findings_summary"})

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Extrahiere aus dem Befundbrief die Untersuchung: Bezeichnung wie gedruckt (title), Art der "
            "Untersuchung nur wenn eindeutig angegeben (kind), Untersuchungsdatum (performed_on), Körperregion "
            "(body_region), Einrichtung (provider_name), Fragestellung (indication) und die Beurteilung bzw. "
            "Zusammenfassung WORTWÖRTLICH (findings_summary). Nichts kürzen, nichts bewerten, nichts ergänzen. "
            "Fehlende Angaben bleiben null."
        )

    def normalize(self, payload: BefundPayload, ctx: CaptureContext) -> BefundPayload:
        payload.title = _squash(payload.title)
        payload.body_region = _squash(payload.body_region)
        payload.provider_name = _squash(payload.provider_name)
        if payload.indication is not None:
            payload.indication = payload.indication.strip() or None
        if payload.findings_summary is not None:  # keep line breaks of the verbatim summary
            payload.findings_summary = payload.findings_summary.strip() or None
        return payload

    def checks(self, payload: BefundPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        today = ctx.today or date.today()
        text = _norm(ctx.document_text.full_text) if ctx.document_text else ""
        checks: list[CaptureCheck] = []
        if payload.performed_on is None:
            checks.append(
                CaptureCheck(
                    item="/performed_on", rule="date_present", status="fail", message=t("capture.date_missing", lang)
                )
            )
        else:
            future = payload.performed_on > today
            checks.append(
                CaptureCheck(
                    item="/performed_on",
                    rule="date_not_future",
                    status="fail" if future else "ok",
                    message=t("capture.date_future" if future else "capture.date_ok", lang),
                )
            )
        if payload.kind is None:
            checks.append(
                CaptureCheck(item="/kind", rule="kind_present", status="warn", message=t("capture.kind_missing", lang))
            )
        if not payload.title:
            checks.append(
                CaptureCheck(
                    item="/title", rule="title_present", status="warn", message=t("capture.title_missing", lang)
                )
            )
        if text:
            for field in ("title", "findings_summary"):
                value = getattr(payload, field)
                if not value:
                    continue
                found = _norm(value) in text
                checks.append(
                    CaptureCheck(
                        item=f"/{field}",
                        rule="verbatim",
                        status="ok" if found else "warn",
                        message=t("capture.verbatim_ok" if found else "capture.verbatim_missing", lang),
                    )
                )
        return checks

    def apply(self, payload: BefundPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        if payload.performed_on is None:
            raise bad_request("missing_date", "The examination date is required")
        provider_id = None
        provider_text = payload.provider_name
        if payload.provider_id and session.get(Provider, payload.provider_id) is not None:
            provider_id, provider_text = payload.provider_id, None
        elif payload.provider_name:
            wanted = payload.provider_name.casefold()
            match = next((p for p in session.scalars(select(Provider)) if p.name.casefold() == wanted), None)
            if match is not None:
                provider_id, provider_text = match.id, None
        document = session.get(Document, ctx.document_id) if ctx.document_id else None
        title = payload.title or (document.title if document is not None and document.title else None)
        procedure = Procedure(
            person_id=ctx.person_id,
            kind=payload.kind or "other",
            title=title or t(f"kind.{payload.kind or 'other'}", ctx.lang),
            body_region=payload.body_region,
            performed_on=payload.performed_on,
            provider_id=provider_id,
            provider_text=provider_text,
            indication=payload.indication,
            findings_summary=payload.findings_summary,
            origin="capture",
        )
        session.add(procedure)
        session.flush()
        if document is not None and document.person_id == ctx.person_id:
            service.link_report(session, procedure, document.id, ctx.user.id if ctx.user else None)
        return [EntityRef(type="procedure", id=procedure.id, label=procedure.title)]
