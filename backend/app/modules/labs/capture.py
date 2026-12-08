"""Capture schema ``labs.lab_report`` ("Erfassen und Prüfen", plan.md §7).

A (cumulative) lab report becomes one item per printed value AND collection date. Items keep what the
source printed (``raw_*``); user corrections go into ``corrected_*`` / ``code`` (``code_source="user"``),
so ``normalize`` stays a pure function of its inputs and never overwrites a correction. Derived fields
(``value_num``, ``unit``, ``ref_*`` ...) are recomputed on every normalize run.

``apply`` writes ``observation`` rows (category ``laboratory``) plus one ``labs_report``; items the user
confirmed get ``verified_at``, unconfirmed included items are stored unverified (shown violet-dashed in the
labs module, never in matrix/charts). A corrected code mapping becomes a user alias of the raw name.
"""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, object_session

from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.observations.service import add_user_alias
from app.core.providers.models import Provider
from app.db import utcnow
from app.i18n import translator
from app.modules.labs.models import LabReport
from app.modules.labs.normalize import ParsedValue, parse_date
from app.modules.labs.service import (
    LAB,
    effective_at_for,
    lab_codes,
    prepare_value,
    resolve_lab_value,
    same_value_exists,
    update_report_dates,
    write_value,
)
from app.modules.labs.units import CodeInfo
from app.schemas import EntityRef
from app.text import slugify

t = translator("app.modules.labs")


class LabItem(BaseModel):
    """One printed value on one collection date."""

    # as printed (never changed by normalize)
    raw_name: str = Field(max_length=200)
    raw_value: str = Field(default="", max_length=100)
    raw_unit: str | None = Field(default=None, max_length=64)
    raw_reference: str | None = Field(default=None, max_length=120)
    raw_flag: str | None = Field(default=None, max_length=16)
    raw_date: str | None = Field(default=None, max_length=40)  # e.g. column header "12.03.26"
    page_no: int | None = None
    bbox: list[float] | None = None
    # user corrections in the review (None = use the printed value)
    corrected_value: str | None = Field(default=None, max_length=100)
    corrected_unit: str | None = Field(default=None, max_length=64)
    corrected_reference: str | None = Field(default=None, max_length=120)
    code: str | None = None
    code_source: Literal["catalog", "user"] | None = None
    collected_on: date | None = None
    include: bool = True
    confirmed: bool = False
    # derived by normalize (recomputed every time)
    value_num: float | None = None
    comparator: str | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    ref_ok: bool | None = None
    flag: str | None = None
    value_ok: bool = False
    no_result: bool = False
    ambiguous: bool = False
    unit_ok: bool | None = None
    value_canonical: float | None = None


class LabReportPayload(BaseModel):
    lab_name: str | None = Field(default=None, max_length=200)
    provider_id: str | None = None
    reported_on: date | None = None
    collected_on: date | None = None  # default for items without own date
    source: Literal["document", "csv", "manual", "parser"] | None = None
    source_key: str | None = Field(default=None, max_length=80)  # e.g. sha256 prefix of an imported file
    items: list[LabItem] = Field(default_factory=list, max_length=5000)


class ExtractedItem(BaseModel):
    """What an extractor (LLM, vision model, fixed parser) may fill: printed text only."""

    raw_name: str = Field(max_length=200, description="Parameter as printed")
    raw_value: str = Field(default="", max_length=100, description="Value as printed incl. <, >, text")
    raw_unit: str | None = Field(default=None, max_length=64, description="Unit as printed")
    raw_reference: str | None = Field(default=None, max_length=120, description="Reference range as printed")
    raw_flag: str | None = Field(default=None, max_length=16, description="Flag as printed (H, L, +, *)")
    raw_date: str | None = Field(default=None, max_length=40, description="Collection date / column header")
    page_no: int | None = None


class ExtractedReport(BaseModel):
    """JSON schema handed to extractors; normalised fields are added by ``normalize`` only."""

    lab_name: str | None = Field(default=None, max_length=200)
    reported_on: date | None = None
    items: list[ExtractedItem] = Field(default_factory=list)


def ctx_session(ctx: CaptureContext) -> Session | None:
    """The context's session (core sets it); ``extra['session']`` / the user's session as fallback for hand-built
    contexts in tests."""
    if ctx.session is not None:
        return ctx.session
    session = ctx.extra.get("session")
    if isinstance(session, Session):
        return session
    if ctx.user is not None:
        return object_session(ctx.user)
    return None


def normalize_payload(payload: LabReportPayload, session: Session, ctx: CaptureContext) -> LabReportPayload:
    codes = lab_codes(session)
    today = ctx.today or date.today()
    items: list[LabItem] = []
    for item in payload.items:
        prepared = prepare_value(
            session,
            codes,
            raw_name=item.raw_name,
            value=item.corrected_value if item.corrected_value is not None else item.raw_value,
            unit=item.corrected_unit if item.corrected_unit is not None else item.raw_unit,
            reference=item.corrected_reference if item.corrected_reference is not None else item.raw_reference,
            flag=item.raw_flag,
            code=item.code,
            code_source=item.code_source,
        )
        parsed, ref = prepared.parsed, prepared.ref
        collected = item.collected_on or parse_date(item.raw_date, today) or payload.collected_on
        items.append(
            item.model_copy(
                update={
                    "code": prepared.code,
                    "code_source": prepared.code_source,
                    "collected_on": collected,
                    "value_num": parsed.value_num,
                    "comparator": parsed.comparator,
                    "value_text": parsed.value_text,
                    "unit": prepared.unit,
                    "ref_low": ref.low if ref else None,
                    "ref_high": ref.high if ref else None,
                    "ref_text": ref.text if ref else None,
                    "ref_ok": ref.ok if ref else None,
                    "flag": prepared.flag,
                    "value_ok": parsed.ok,
                    "no_result": parsed.no_result,
                    "ambiguous": parsed.ambiguous,
                    "unit_ok": prepared.unit_ok,
                    "value_canonical": prepared.canonical(),
                }
            )
        )
    return payload.model_copy(update={"items": items})


def item_checks(
    payload: LabReportPayload,
    codes: dict[str, CodeInfo],
    ctx: CaptureContext,
    session: Session | None,
) -> list[CaptureCheck]:
    """Visible check marks per item (plan.md §7 step 6). Messages are short and contain no values."""
    lang = ctx.lang
    today = ctx.today or date.today()
    checks: list[CaptureCheck] = []
    if not payload.items:
        checks.append(CaptureCheck(rule="items_present", status="fail", message=t("checks.no_items", lang)))
    for index, item in enumerate(payload.items):
        if not item.include:
            continue
        pointer = f"/items/{index}"
        page = item.page_no

        def add(field: str, rule: str, status: str, key: str, *, _pointer: str = pointer, _page: Any = page) -> None:
            checks.append(
                CaptureCheck(
                    item=f"{_pointer}/{field}",
                    rule=rule,
                    status=status,  # type: ignore[arg-type]
                    message=t(f"checks.{key}", lang),
                    page_no=_page,
                )
            )

        info = codes.get(item.code) if item.code else None
        add("code", "mapped", "ok" if info else "warn", "mapped" if info else "unmapped")
        if item.no_result:
            add("value", "value_parsed", "fail", "no_result")
        elif not item.value_ok:
            add("value", "value_parsed", "fail", "value_missing")
        elif item.value_num is None and info is not None and info.value_type == "quantity":
            add("value", "value_parsed", "warn", "value_text")
        else:
            add("value", "value_parsed", "ok", "value_ok")
        if item.ambiguous:
            add("value", "number_ambiguous", "warn", "number_ambiguous")
        if item.unit_ok is True:
            add("unit", "unit_matches", "ok", "unit_ok")
        elif item.unit_ok is False:
            add("unit", "unit_matches", "warn", "unit_missing" if not item.unit else "unit_mismatch")
        if info is not None and item.value_canonical is not None:
            low, high = info.plausible_min, info.plausible_max
            implausible = (low is not None and item.value_canonical < low) or (
                high is not None and item.value_canonical > high
            )
            add("value", "plausible", "fail" if implausible else "ok", "implausible" if implausible else "plausible")
        if item.ref_ok is False:
            add("reference", "reference_parsed", "warn", "reference_unparsed")
        elif item.ref_ok is True:
            add("reference", "reference_parsed", "ok", "reference_ok")
        if item.collected_on is None:
            add("collected_on", "date_present", "fail", "date_missing")
        elif item.collected_on > today:
            add("collected_on", "date_not_future", "fail", "date_future")
        else:
            add("collected_on", "date_not_future", "ok", "date_ok")
        if session is not None and item.code and item.collected_on and item.value_ok and not item.no_result:
            parsed = ParsedValue(ok=True, value_num=item.value_num, value_text=item.value_text)
            if same_value_exists(session, ctx.person_id, item.code, effective_at_for(item.collected_on), parsed):
                add("value", "duplicate", "warn", "duplicate")
    return checks


def source_ref_for(payload: LabReportPayload, item: LabItem, ctx: CaptureContext, seen: dict[str, int]) -> str:
    origin = payload.source_key or ctx.document_id or ctx.extra.get("capture_id") or "capture"
    name = item.code or slugify(item.raw_name, max_length=60)
    key = f"labs:{origin}:{name}:{item.collected_on.isoformat() if item.collected_on else '-'}"
    seen[key] = seen.get(key, 0) + 1
    if seen[key] > 1:
        key = f"{key}:{seen[key]}"
    if len(key) > 200:
        key = "labs:" + hashlib.sha256(key.encode()).hexdigest()
    return key


def _auto_code(session: Session, codes: dict[str, CodeInfo], raw_name: str, unit: str | None) -> str | None:
    """The code the automatic mapping (name + unit) gives; a correction to another code is learned as alias."""
    info, _ = resolve_lab_value(session, codes, raw_name, unit)
    return info.id if info is not None else None


def apply_payload(payload: LabReportPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
    """Write the reviewed payload (caller commits)."""
    codes = lab_codes(session)
    payload = normalize_payload(payload, session, ctx)
    usable = [
        (index, item)
        for index, item in enumerate(payload.items)
        if item.include and item.value_ok and not item.no_result and item.collected_on
    ]
    checks_by_item: dict[int, list[dict[str, Any]]] = {}
    for check in item_checks(payload, codes, ctx, None):
        if check.item and check.item.startswith("/items/"):
            checks_by_item.setdefault(int(check.item.split("/")[2]), []).append(check.model_dump(mode="json"))
    capture_id = ctx.extra.get("capture_id")
    provider_id = payload.provider_id if payload.provider_id and session.get(Provider, payload.provider_id) else None
    if payload.source == "csv":
        source = "csv"
    elif ctx.document_id or payload.source == "document":
        source = "document"
    else:
        source = "manual"
    report = LabReport(
        person_id=ctx.person_id,
        document_id=ctx.document_id,
        provider_id=provider_id,
        capture_id=capture_id if isinstance(capture_id, str) else None,
        lab_name=payload.lab_name,
        reported_at=payload.reported_on,
        source="csv" if source == "csv" else ("document" if source == "document" else "capture"),
        source_ref=f"{source}:{payload.source_key}" if payload.source_key else None,
        created_by=ctx.user.id if ctx.user is not None else None,
    )
    session.add(report)
    session.flush()
    refs = [EntityRef(type="lab_report", id=report.id, label=payload.lab_name or "")]
    seen: dict[str, int] = {}
    now = utcnow()
    learned: set[tuple[str, str]] = set()
    for index, item in usable:
        assert item.collected_on is not None
        if item.code_source == "user" and item.code and item.code in codes:
            key = (item.code, item.raw_name)
            unit = item.corrected_unit if item.corrected_unit is not None else item.raw_unit
            if key not in learned and _auto_code(session, codes, item.raw_name, unit) != item.code:
                add_user_alias(session, item.code, item.raw_name, ctx.lang)
                learned.add(key)
        prepared = prepare_value(
            session,
            codes,
            raw_name=item.raw_name,
            value=item.corrected_value if item.corrected_value is not None else item.raw_value,
            unit=item.corrected_unit if item.corrected_unit is not None else item.raw_unit,
            reference=item.corrected_reference if item.corrected_reference is not None else item.raw_reference,
            flag=item.raw_flag,
            code=item.code,
            code_source="user" if item.code_source == "user" else item.code_source,
        )
        obs, _created = write_value(
            session,
            person_id=ctx.person_id,
            prepared=prepared,
            day=item.collected_on,
            source=source,
            source_ref=source_ref_for(payload, item, ctx, seen),
            verified_at=now if item.confirmed else None,
            report=report,
            raw_name=item.raw_name,
            raw_value=item.raw_value,
            raw_unit=item.raw_unit,
            raw_reference=item.raw_reference,
            raw_flag=item.raw_flag,
            document_id=ctx.document_id,
            page_no=item.page_no,
            capture_id=capture_id if isinstance(capture_id, str) else None,
            extraction_method=ctx.extra.get("method") if isinstance(ctx.extra.get("method"), str) else None,
            checks=checks_by_item.get(index),
            created_by=ctx.user.id if ctx.user is not None else None,
        )
        refs.append(EntityRef(type="observation", id=obs.id, label=obs.code or obs.raw_name or ""))
    session.flush()
    update_report_dates(session, report)
    return refs


class LabReportSchema(CaptureSchema[LabReportPayload]):
    kind: ClassVar[str] = "labs.lab_report"
    module: ClassVar[str] = "labs"
    document_kinds: ClassVar[list[str]] = ["lab_report"]
    payload_model = LabReportPayload
    schema_version: ClassVar[int] = 1
    label: ClassVar[dict[str, str]] = {"de": "Laborbefund", "en": "Lab report"}
    # The core "value_in_text" check (page + bbox evidence) only looks at what is printed on the report: raw_*
    # fields and the lab name. Codes, normalised units, flags and bookkeeping fields are never in the text.
    verbatim_fields: ClassVar[frozenset[str] | None] = frozenset(
        {"raw_name", "raw_value", "raw_unit", "raw_reference", "raw_date", "lab_name"}
    )

    def json_schema(self) -> dict[str, Any]:
        """Extractors only see the printed fields (codes, corrections and confirmations are human-only)."""
        return ExtractedReport.model_json_schema()

    def prompt(self, ctx: CaptureContext) -> str:
        return t("capture.prompt", ctx.lang)

    def normalize(self, payload: LabReportPayload, ctx: CaptureContext) -> LabReportPayload:
        session = ctx_session(ctx)
        if session is None:
            return payload
        return normalize_payload(payload, session, ctx)

    def checks(self, payload: LabReportPayload, ctx: CaptureContext) -> list[CaptureCheck]:
        session = ctx_session(ctx)
        codes = lab_codes(session) if session is not None else {}
        return item_checks(payload, codes, ctx, session)

    def apply(self, payload: LabReportPayload, ctx: CaptureContext, session: Session) -> list[EntityRef]:
        return apply_payload(payload, ctx, session)


__all__ = ["LAB", "ExtractedReport", "LabItem", "LabReportPayload", "LabReportSchema"]
