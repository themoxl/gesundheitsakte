"""Capture schema example ("Erfassen und Prüfen"): payload model + checks + apply."""

from __future__ import annotations

from datetime import date
from typing import ClassVar

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.modules._template.models import TemplateEntry
from app.schemas import EntityRef


class TemplateItem(BaseModel):
    title: str
    entry_date: date
    value: float | None = None


class TemplatePayload(BaseModel):
    items: list[TemplateItem] = Field(default_factory=list)


class TemplateCaptureSchema(CaptureSchema[TemplatePayload]):
    kind: ClassVar[str] = "template.entries"
    module: ClassVar[str] = "template"
    document_kinds: ClassVar[list[str]] = ["other"]
    payload_model = TemplatePayload
    label: ClassVar[dict[str, str]] = {"de": "Vorlage-Einträge", "en": "Template entries"}

    def prompt(self, ctx: CaptureContext) -> str:
        return "Extrahiere alle Einträge mit Titel und Datum. Erfinde nichts."

    def checks(self, payload: TemplatePayload, ctx: CaptureContext) -> list[CaptureCheck]:
        checks: list[CaptureCheck] = []
        text = ctx.document_text.full_text if ctx.document_text else ""
        today = ctx.today or date.today()
        for index, item in enumerate(payload.items):
            pointer = f"/items/{index}"
            if text:
                found = item.title in text
                checks.append(
                    CaptureCheck(
                        item=pointer + "/title",
                        rule="verbatim",
                        status="ok" if found else "warn",
                        message="steht im Text" if found else "nicht wörtlich im Text",
                    )
                )
            future = item.entry_date > today
            checks.append(
                CaptureCheck(
                    item=pointer + "/entry_date",
                    rule="date_not_future",
                    status="fail" if future else "ok",
                    message="Datum liegt in der Zukunft" if future else "Datum plausibel",
                )
            )
        return checks

    def apply(self, payload: TemplatePayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        refs: list[EntityRef] = []
        for item in payload.items:
            entry = TemplateEntry(
                person_id=ctx.person_id, title=item.title, entry_date=item.entry_date, value=item.value
            )
            session.add(entry)
            session.flush()
            refs.append(EntityRef(type="template_entry", id=entry.id, label=entry.title))
        return refs
