"""Capture schema ``conditions.arztbrief``: diagnoses from a doctor's letter, codes exactly as printed.

No inference: a status is only filled from a qualifier that is *printed* (ICD-10-GM "Zusatzkennzeichen"
G/V/A after the code, or "V.a."/"Verdacht auf"/"Ausschluss"/"gesichert" in the text). Everything else
stays empty and the review queue asks the human.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.documents.models import Document
from app.core.providers.models import Provider
from app.i18n import translator
from app.modules.conditions import service
from app.modules.conditions.dates import PartialDate, is_future
from app.modules.conditions.icd10gm import BASE_CODE_RE, base_code
from app.modules.conditions.models import Condition
from app.schemas import EntityRef

t = translator(__package__)

_QUALIFIER = re.compile(r"(?<![A-Z])([GVAZ])(?![A-Z])")
_SUSPECTED = re.compile(r"^\s*(?:v\.\s?a\.|verdacht\b)", re.IGNORECASE)
_EXCLUDED = re.compile(r"^\s*(ausschluss|ausschl\.|ausgeschlossen)", re.IGNORECASE)
_CONFIRMED = re.compile(r"^\s*(gesichert|gesicherte)", re.IGNORECASE)
_QUALIFIER_STATUS = {"G": "active", "V": "suspected", "A": "excluded"}  # "Z" (Zustand nach) is left to the human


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


class ArztbriefDiagnosis(BaseModel):
    text: str = Field(min_length=1, max_length=300, description="Diagnosis wording exactly as printed")
    icd10_code: str | None = Field(
        default=None, max_length=32, description="ICD-10-GM code exactly as printed incl. qualifiers (G/V/A/Z, R/L/B)"
    )
    status: Literal["active", "resolved", "suspected", "excluded"] | None = Field(
        default=None, description="Only if the status is printed; otherwise null"
    )
    status_text: str | None = Field(
        default=None, max_length=80, description="Qualifier as printed, e.g. 'V.a.', 'Z.n.'"
    )
    onset: PartialDate = Field(default=None, description="Onset if printed: YYYY, YYYY-MM or YYYY-MM-DD")
    resolved: PartialDate = None
    include: bool = Field(default=True, description="Reviewer switch: apply this diagnosis")


class ArztbriefPayload(BaseModel):
    document_date: date | None = Field(default=None, description="Date of the letter as printed")
    provider_name: str | None = Field(default=None, max_length=200, description="Issuing practice/clinic as printed")
    provider_id: str | None = Field(default=None, description="Chosen provider (set by the reviewer)")
    diagnoses: list[ArztbriefDiagnosis] = Field(default_factory=list)

    _d = field_validator("document_date", mode="before")(parse_german_date)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _norm(text: str) -> str:
    return _squash(text).casefold()


def printed_status(item: ArztbriefDiagnosis) -> str | None:
    """Status from printed qualifiers only (see module docstring)."""
    if item.icd10_code:
        match = BASE_CODE_RE.search(item.icd10_code.upper())
        if match is not None:
            qualifier = _QUALIFIER.search(item.icd10_code.upper()[match.end() :])
            if qualifier and qualifier.group(1) in _QUALIFIER_STATUS:
                return _QUALIFIER_STATUS[qualifier.group(1)]
    for text in (item.status_text or "", item.text):
        if _SUSPECTED.match(text):
            return "suspected"
        if _EXCLUDED.match(text):
            return "excluded"
        if _CONFIRMED.match(text):
            return "active"
    return None


class ArztbriefSchema(CaptureSchema[ArztbriefPayload]):
    kind: ClassVar[str] = "conditions.arztbrief"
    module: ClassVar[str] = "conditions"
    document_kinds: ClassVar[list[str]] = ["letter", "examination_report", "imaging_report", "other"]
    payload_model = ArztbriefPayload
    label: ClassVar[dict[str, str]] = {"de": "Arztbrief: Diagnosen", "en": "Doctor's letter: diagnoses"}
    # core "value_in_text" check: not for the reviewer's provider choice, and not for text/icd10_code, which
    # ``checks`` already compares with the letter (rule "verbatim") - no double hints
    verbatim_exclude: ClassVar[frozenset[str]] = frozenset({"provider_id", "text", "icd10_code"})

    def prompt(self, ctx: CaptureContext) -> str:
        return (
            "Extrahiere aus dem Arztbrief alle Diagnosen genau so, wie sie gedruckt sind: Wortlaut (text), "
            "ICD-10-GM-Code mit allen Zusatzkennzeichen exakt wie gedruckt (icd10_code), ein gedrucktes "
            "Statuskennzeichen wie 'V.a.' oder 'Z.n.' (status_text), Beginn nur wenn angegeben (onset), "
            "Datum des Briefs (document_date) und die ausstellende Einrichtung (provider_name). "
            "Setze status nur, wenn er ausdrücklich gedruckt ist. Erfinde nichts, leite nichts ab, "
            "ergänze keine Codes. Fehlende Angaben bleiben null."
        )

    def normalize(self, payload: ArztbriefPayload, ctx: CaptureContext) -> ArztbriefPayload:
        if payload.provider_name:
            payload.provider_name = _squash(payload.provider_name) or None
        for item in payload.diagnoses:
            item.text = _squash(item.text)
            if item.icd10_code:
                item.icd10_code = _squash(item.icd10_code).upper() or None
            if item.status_text:
                item.status_text = _squash(item.status_text) or None
            if item.status is None:
                status = printed_status(item)
                if status is not None:
                    item.status = status  # type: ignore[assignment]
        return payload

    def checks(self, payload: ArztbriefPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        lang = ctx.lang
        today = ctx.today or date.today()
        text = _norm(ctx.document_text.full_text) if ctx.document_text else ""
        compact_text = text.replace(" ", "").upper()
        checks: list[CaptureCheck] = []
        if not payload.diagnoses:
            checks.append(CaptureCheck(rule="not_empty", status="warn", message=t("capture.empty", lang)))
        if payload.document_date:
            future = payload.document_date > today
            checks.append(
                CaptureCheck(
                    item="/document_date",
                    rule="date_not_future",
                    status="fail" if future else "ok",
                    message=t("capture.date_future" if future else "capture.date_ok", lang),
                )
            )
        for index, item in enumerate(payload.diagnoses):
            pointer = f"/diagnoses/{index}"
            if text:
                found = _norm(item.text) in text
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/text",
                        rule="verbatim",
                        status="ok" if found else "warn",
                        message=t("capture.verbatim_ok" if found else "capture.verbatim_missing", lang),
                    )
                )
            if item.icd10_code:
                base = base_code(item.icd10_code)
                if base is None:
                    checks.append(
                        CaptureCheck(
                            item=f"{pointer}/icd10_code",
                            rule="code_format",
                            status="warn",
                            message=t("capture.code_format", lang),
                        )
                    )
                elif text:
                    found = base.replace(".", "") in compact_text.replace(".", "")
                    checks.append(
                        CaptureCheck(
                            item=f"{pointer}/icd10_code",
                            rule="verbatim",
                            status="ok" if found else "warn",
                            message=t("capture.code_ok" if found else "capture.code_missing", lang),
                        )
                    )
            if item.status is None:
                checks.append(
                    CaptureCheck(
                        item=f"{pointer}/status",
                        rule="status_present",
                        status="warn",
                        message=t("capture.status_missing", lang),
                    )
                )
            for field in ("onset", "resolved"):
                value = getattr(item, field)
                if value:
                    future = is_future(value, today)
                    checks.append(
                        CaptureCheck(
                            item=f"{pointer}/{field}",
                            rule="date_not_future",
                            status="fail" if future else "ok",
                            message=t("capture.date_future" if future else "capture.date_ok", lang),
                        )
                    )
        return checks

    def apply(self, payload: ArztbriefPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        provider_id = None
        provider_text = payload.provider_name
        if payload.provider_id and session.get(Provider, payload.provider_id) is not None:
            provider_id, provider_text = payload.provider_id, None
        elif payload.provider_name:
            wanted = payload.provider_name.casefold()
            match = next((p for p in session.scalars(select(Provider)) if p.name.casefold() == wanted), None)
            if match is not None:
                provider_id, provider_text = match.id, None
        document_id = None
        if ctx.document_id:
            document = session.get(Document, ctx.document_id)
            if document is not None and document.person_id == ctx.person_id:
                document_id = document.id
        existing = list(session.scalars(select(Condition).where(Condition.person_id == ctx.person_id)))
        refs: list[EntityRef] = []
        for item in payload.diagnoses:
            if not item.include:
                continue
            duplicate = next(
                (
                    c
                    for c in existing
                    if _norm(c.display_text) == _norm(item.text)
                    and base_code(c.icd10_code) == base_code(item.icd10_code)
                ),
                None,
            )
            condition = duplicate or Condition(
                person_id=ctx.person_id,
                display_text=item.text,
                icd10_code=item.icd10_code,
                status=item.status or "active",
                onset=item.onset,
                resolved=item.resolved,
                recorded_on=payload.document_date,
                provider_id=provider_id,
                provider_text=provider_text,
                origin="capture",
            )
            if duplicate is None:
                session.add(condition)
                session.flush()
                existing.append(condition)
            if document_id:
                service.link_source(session, condition, document_id, ctx.user.id if ctx.user else None)
            refs.append(EntityRef(type="condition", id=condition.id, label=condition.display_text))
        return refs
