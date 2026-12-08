"""Labs API, mounted at ``/api/v1/labs``. Every person-scoped route checks access (403/404)."""

from __future__ import annotations

import csv
import io
import json
from datetime import date

from fastapi import APIRouter, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.capture.contract import CaptureContext
from app.core.capture.models import Capture
from app.core.documents.models import Document
from app.core.documents.service import get_document_text
from app.core.observations.models import Observation
from app.core.observations.service import add_user_alias
from app.core.providers.models import Provider
from app.core.settings.service import get_setting
from app.db import SessionDep, utcnow
from app.errors import ApiError, bad_request, not_found
from app.i18n import normalize_lang
from app.modules.labs.capture import LabReportPayload, LabReportSchema, item_checks, normalize_payload
from app.modules.labs.csv_import import CsvError, build_payload, parse_csv, payload_dates
from app.modules.labs.models import LabReport
from app.modules.labs.providers import unit_label
from app.modules.labs.report_data import report_dataset
from app.modules.labs.schemas import (
    CsvImportResult,
    CsvMapping,
    CsvPreview,
    DerivedSeries,
    LabCatalogRead,
    LabCompare,
    LabEntryCreate,
    LabMatrix,
    LabReportDetail,
    LabReportRead,
    LabReportScope,
    LabReportUpdate,
    LabSeries,
    LabStats,
    LabValueRead,
    LabValueUpdate,
    LatestLabs,
    PanelInfo,
    UnitSystemParam,
    VerifyRequest,
    VerifyResult,
)
from app.modules.labs.service import (
    LAB,
    PANELS,
    build_compare,
    build_derived_series,
    build_latest,
    build_matrix,
    build_series,
    code_info_read,
    effective_at_for,
    lab_codes,
    local_day,
    marker_info,
    markers_for,
    panel_order,
    prepare_value,
    resolve_lab_value,
    unverified_count,
    update_report_dates,
    value_read,
    write_value,
)
from app.modules.labs.units import to_canonical
from app.schemas import Page

router = APIRouter()
SCHEMA = LabReportSchema()


def _lang(session: Session, user: User) -> str:
    return normalize_lang(get_setting(session, "language", user.id))


def _unit_system(session: Session, user: User, requested: UnitSystemParam | None) -> UnitSystemParam:
    if requested:
        return requested
    stored = get_setting(session, "labs.unit_system", user.id)
    return stored if stored in ("conventional", "si") else "conventional"


def _value(session: Session, user: User, value_id: str, *, write: bool) -> Observation:
    obs = session.get(Observation, value_id)
    if obs is None or obs.category != LAB:
        raise not_found("value")
    require_person_access(session, user, obs.person_id, write=write)
    return obs


def _report(session: Session, user: User, report_id: str, *, write: bool) -> LabReport:
    report = session.get(LabReport, report_id)
    if report is None:
        raise not_found("report")
    require_person_access(session, user, report.person_id, write=write)
    return report


def _check_links(session: Session, person_id: str, document_id: str | None, provider_id: str | None) -> None:
    if document_id:
        document = session.get(Document, document_id)
        if document is None or document.person_id != person_id:
            raise bad_request("invalid_document", "Document not found for this person")
    if provider_id and session.get(Provider, provider_id) is None:
        raise bad_request("invalid_provider", "Provider not found")


def _report_base(session: Session, report: LabReport) -> tuple[dict, list[Observation]]:
    values = list(
        session.scalars(
            select(Observation)
            .where(Observation.group_id == report.id, Observation.category == LAB)
            .order_by(Observation.effective_at)
        )
    )
    base = {
        "id": report.id,
        "person_id": report.person_id,
        "document_id": report.document_id,
        "provider_id": report.provider_id,
        "capture_id": report.capture_id,
        "lab_name": report.lab_name,
        "title": report.title,
        "collected_at": report.collected_at,
        "reported_at": report.reported_at,
        "source": report.source,
        "note": report.note,
        "dates": sorted({local_day(v.effective_at) for v in values}),
        "value_count": len(values),
        "unverified_count": sum(1 for v in values if v.verified_at is None),
        "created_at": report.created_at,
        "updated_at": report.updated_at,
    }
    return base, values


def _report_read(session: Session, report: LabReport) -> LabReportRead:
    return LabReportRead(**_report_base(session, report)[0])


def _report_detail(session: Session, report: LabReport, lang: str = "de") -> LabReportDetail:
    base, values = _report_base(session, report)
    codes = lab_codes(session)
    return LabReportDetail(**base, values=[value_read(v, codes, lang) for v in values])


# --- catalog ---------------------------------------------------------------------------------------
@router.get("/catalog", response_model=LabCatalogRead)
def get_catalog(_user: CurrentUser, session: SessionDep) -> LabCatalogRead:
    """Lab codes (with conventional/SI units), panels and derived markers."""
    codes = lab_codes(session)
    counts: dict[str, int] = {}
    for info in codes.values():
        counts[info.panel or "sonstige"] = counts.get(info.panel or "sonstige", 0) + 1
    panels = [PanelInfo(id=p, order=panel_order(p), count=counts.get(p, 0)) for p in PANELS if counts.get(p)]
    panels += [PanelInfo(id=p, order=panel_order(p), count=c) for p, c in counts.items() if p not in PANELS]
    return LabCatalogRead(
        panels=panels,
        codes=[code_info_read(info) for info in codes.values()],
        markers=[marker_info(m) for m in markers_for(session)],
    )


# --- views -----------------------------------------------------------------------------------------
@router.get("/report/scope", response_model=LabReportScope)
def get_report_scope(
    person: ReadablePerson,
    session: SessionDep,
    date_from: date | None = None,
    date_to: date | None = None,
    code: list[str] | None = Query(default=None, max_length=300),
) -> LabReportScope:
    """Exact number of verified lab measurements included in the requested AI report."""
    if date_from is not None and date_to is not None and date_from > date_to:
        raise bad_request("invalid_date_range", "The start date must not be after the end date")
    return report_dataset(session, person.id, date_from=date_from, date_to=date_to, codes=code).scope


@router.get("/matrix", response_model=LabMatrix)
def get_matrix(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    panel: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    unit_system: UnitSystemParam | None = None,
    include_derived: bool = True,
) -> LabMatrix:
    """Codes x collection dates (verified values only), grouped by panel, plus derived markers."""
    return build_matrix(
        session,
        person.id,
        unit_system=_unit_system(session, user, unit_system),
        panel=panel,
        date_from=date_from,
        date_to=date_to,
        include_derived=include_derived,
        lang=_lang(session, user),
    )


@router.get("/series", response_model=LabSeries)
def get_series(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    code: str,
    unit_system: UnitSystemParam | None = None,
) -> LabSeries:
    """Verified values of one code, oldest first, converted into the chosen unit system."""
    info = lab_codes(session).get(code)
    if info is None:
        raise not_found("code")
    return build_series(session, person.id, info, unit_system=_unit_system(session, user, unit_system))


@router.get("/derived/{marker_id}/series", response_model=DerivedSeries)
def get_derived_series(marker_id: str, person: ReadablePerson, session: SessionDep) -> DerivedSeries:
    marker = next((m for m in markers_for(session) if m.id == marker_id), None)
    if marker is None:
        raise not_found("marker")
    return build_derived_series(session, person.id, marker)


@router.get("/compare", response_model=LabCompare)
def get_compare(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    date_a: date | None = None,
    date_b: date | None = None,
    unit_system: UnitSystemParam | None = None,
) -> LabCompare:
    """Two collection dates side by side (difference only for plain numbers in the same unit)."""
    return build_compare(
        session,
        person.id,
        date_a,
        date_b,
        unit_system=_unit_system(session, user, unit_system),
        lang=_lang(session, user),
    )


@router.get("/latest", response_model=LatestLabs)
def get_latest(
    person: ReadablePerson, user: CurrentUser, session: SessionDep, limit: int = Query(12, ge=1, le=100)
) -> LatestLabs:
    """Values of the most recent collection date (dashboard widget)."""
    return build_latest(session, person.id, limit=limit, lang=_lang(session, user))


@router.get("/stats", response_model=LabStats)
def get_stats(person: ReadablePerson, session: SessionDep) -> LabStats:
    base = select(Observation).where(Observation.person_id == person.id, Observation.category == LAB)
    verified = base.where(Observation.verified_at.is_not(None))
    first, last = session.execute(
        select(func.min(Observation.effective_at), func.max(Observation.effective_at)).where(
            Observation.person_id == person.id, Observation.category == LAB, Observation.verified_at.is_not(None)
        )
    ).one()
    return LabStats(
        reports=session.scalar(select(func.count()).select_from(LabReport).where(LabReport.person_id == person.id))
        or 0,
        values=session.scalar(select(func.count()).select_from(verified.subquery())) or 0,
        unverified=unverified_count(session, person.id),
        codes=session.scalar(
            select(func.count(func.distinct(Observation.code))).where(
                Observation.person_id == person.id, Observation.category == LAB, Observation.verified_at.is_not(None)
            )
        )
        or 0,
        first_date=local_day(first) if first else None,
        last_date=local_day(last) if last else None,
    )


@router.get("/export.csv", response_class=Response)
def export_csv(
    person: ReadablePerson, user: CurrentUser, session: SessionDep, unit_system: UnitSystemParam | None = None
) -> Response:
    """Matrix as CSV in the ``Labor-CSV`` layout (``Parameter;Einheit;Normbereich;Wert_<Datum>…``)."""
    matrix = build_matrix(
        session, person.id, unit_system=_unit_system(session, user, unit_system), include_derived=False
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        ["Parameter", "Einheit", "Normbereich", *[f"Wert_{d.date.strftime('%d.%m.%Y')}" for d in matrix.dates]]
    )

    def number(value: float) -> str:
        return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", ",")

    for row in matrix.rows:
        cells = {c.date: c for c in row.cells}
        latest = row.cells[-1] if row.cells else None
        reference = latest.ref_text if latest and latest.ref_text else ""
        values = []
        for d in matrix.dates:
            cell = cells.get(d.date)
            if cell is None:
                values.append("")
            elif cell.value_num is not None:
                values.append(f"{cell.comparator or ''}{number(cell.value_num)}")
            else:
                values.append(cell.value_text or "")
        writer.writerow([row.names.get("de", row.name), unit_label(row.unit), reference, *values])
    filename = f"labor-{person.slug}.csv"
    return Response(
        content=buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- values ----------------------------------------------------------------------------------------
@router.get("/values", response_model=Page[LabValueRead])
def list_values(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    verified: bool | None = None,
    code: str | None = None,
    report_id: str | None = None,
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> Page[LabValueRead]:
    query = select(Observation).where(Observation.person_id == person.id, Observation.category == LAB)
    if verified is True:
        query = query.where(Observation.verified_at.is_not(None))
    elif verified is False:
        query = query.where(Observation.verified_at.is_(None))
    if code:
        query = query.where(Observation.code == code)
    if report_id:
        query = query.where(Observation.group_id == report_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(Observation.effective_at.desc(), Observation.created_at.desc(), Observation.id)
        .limit(limit)
        .offset(offset)
    )
    codes, lang = lab_codes(session), _lang(session, user)
    return Page(items=[value_read(o, codes, lang) for o in rows], total=total)


@router.get("/values/{value_id}", response_model=LabValueRead)
def get_value(value_id: str, user: CurrentUser, session: SessionDep) -> LabValueRead:
    obs = _value(session, user, value_id, write=False)
    return value_read(obs, lab_codes(session), _lang(session, user))


@router.patch("/values/{value_id}", response_model=LabValueRead)
def update_value(value_id: str, body: LabValueUpdate, user: CurrentUser, session: SessionDep) -> LabValueRead:
    """Correct the normalised view of one value; ``raw_*`` stays as printed. A new code mapping is learned as
    an alias of the raw name (``learn_alias``)."""
    obs = _value(session, user, value_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    codes = lab_codes(session)
    code = obs.code
    if "code" in changes:
        if body.code is not None and body.code not in codes:
            raise bad_request("unknown_code", "Unknown lab code")
        code = body.code
        if code and body.learn_alias and obs.raw_name:
            auto, _ = resolve_lab_value(session, codes, obs.raw_name, obs.raw_unit)
            if auto is None or auto.id != code:  # learned only where the automatic mapping (name + unit) differs
                add_user_alias(session, code, obs.raw_name, _lang(session, user))
    if {"code", "value", "unit", "reference"} & changes.keys():
        prepared = prepare_value(
            session,
            codes,
            raw_name=obs.raw_name,
            value=body.value if "value" in changes else (obs.raw_value or _current_value_text(obs)),
            unit=body.unit if "unit" in changes else (obs.raw_unit if obs.raw_unit is not None else obs.unit),
            reference=body.reference if "reference" in changes else (obs.raw_reference or obs.ref_text),
            code=code,
            code_source="user",
        )
        if "value" in changes and not prepared.parsed.ok:
            raise bad_request("invalid_value", "Value could not be read")
        if "value" in changes or "code" in changes or "unit" in changes:
            obs.value_num = prepared.parsed.value_num
            obs.comparator = prepared.parsed.comparator
            obs.value_text = prepared.parsed.value_text
            obs.unit = prepared.unit
        if "reference" in changes:
            ref = prepared.ref
            obs.ref_low, obs.ref_high, obs.ref_text = (ref.low, ref.high, ref.text) if ref else (None, None, None)
        obs.code = code
        obs.loinc = codes[code].loinc if code and code in codes else None
        obs.value_canonical, obs.unit_canonical = to_canonical(codes.get(code or ""), obs.value_num, obs.unit)
    if body.collected_on is not None:
        obs.effective_at = effective_at_for(body.collected_on)
    if "note" in changes:
        obs.note = body.note
    if body.verified is not None:
        obs.verified_at = utcnow() if body.verified else None
    session.flush()
    if obs.group_id:
        report = session.get(LabReport, obs.group_id)
        if report is not None:
            update_report_dates(session, report)
    session.commit()
    return value_read(obs, codes, _lang(session, user))


def _current_value_text(obs: Observation) -> str | None:
    if obs.value_num is not None:
        return f"{obs.comparator or ''}{obs.value_num}"
    return obs.value_text


@router.post("/values/verify", response_model=VerifyResult)
def verify_values(body: VerifyRequest, user: CurrentUser, session: SessionDep) -> VerifyResult:
    """Confirm values (human check). Every value's person must be writable."""
    rows = list(session.scalars(select(Observation).where(Observation.id.in_(body.ids), Observation.category == LAB)))
    if len(rows) != len(set(body.ids)):
        raise not_found("value")
    for person_id in {r.person_id for r in rows}:
        require_person_access(session, user, person_id, write=True)
    now = utcnow()
    count = 0
    for row in rows:
        if row.verified_at is None:
            row.verified_at = now
            count += 1
    session.commit()
    return VerifyResult(verified=count)


@router.delete("/values/{value_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_value(value_id: str, user: CurrentUser, session: SessionDep) -> None:
    obs = _value(session, user, value_id, write=True)
    group_id = obs.group_id
    session.delete(obs)
    session.flush()
    if group_id:
        report = session.get(LabReport, group_id)
        if report is not None:
            update_report_dates(session, report)
    session.commit()


# --- reports ---------------------------------------------------------------------------------------
@router.get("/reports", response_model=Page[LabReportRead])
def list_reports(
    person: ReadablePerson,
    session: SessionDep,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> Page[LabReportRead]:
    query = select(LabReport).where(LabReport.person_id == person.id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(LabReport.collected_at.desc().nulls_last(), LabReport.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page(items=[_report_read(session, r) for r in rows], total=total)


@router.get("/reports/{report_id}", response_model=LabReportDetail)
def get_report(report_id: str, user: CurrentUser, session: SessionDep) -> LabReportDetail:
    report = _report(session, user, report_id, write=False)
    return _report_detail(session, report, lang=_lang(session, user))


@router.patch("/reports/{report_id}", response_model=LabReportDetail)
def update_report(report_id: str, body: LabReportUpdate, user: CurrentUser, session: SessionDep) -> LabReportDetail:
    report = _report(session, user, report_id, write=True)
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    _check_links(session, report.person_id, changes.get("document_id"), changes.get("provider_id"))
    for key, value in changes.items():
        setattr(report, key, value)
    if "lab_name" in changes or "document_id" in changes:
        for obs in session.scalars(select(Observation).where(Observation.group_id == report.id)):
            if "lab_name" in changes:
                obs.lab_name = report.lab_name
            if "document_id" in changes:
                obs.document_id = report.document_id
    session.commit()
    return _report_detail(session, report, lang=_lang(session, user))


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: str, user: CurrentUser, session: SessionDep) -> None:
    """Delete a report together with its values (the source document stays)."""
    report = _report(session, user, report_id, write=True)
    session.execute(delete(Observation).where(Observation.group_id == report.id, Observation.category == LAB))
    session.delete(report)
    session.commit()


# --- manual entry ----------------------------------------------------------------------------------
@router.post("/entries", response_model=LabReportDetail, status_code=status.HTTP_201_CREATED)
def create_entry(body: LabEntryCreate, user: CurrentUser, session: SessionDep) -> LabReportDetail:
    """Manual entry form: one collection date, several values, verified immediately."""
    require_person_access(session, user, body.person_id, write=True)
    _check_links(session, body.person_id, body.document_id, body.provider_id)
    codes = lab_codes(session)
    prepared_items = []
    for index, item in enumerate(body.items):
        if item.code not in codes:
            raise bad_request("unknown_code", "Unknown lab code", index=index)
        prepared = prepare_value(
            session,
            codes,
            raw_name=codes[item.code].name("de"),
            value=item.value,
            unit=item.unit if item.unit is not None else codes[item.code].canonical_unit,
            reference=item.reference,
            flag=item.flag,
            code=item.code,
            code_source="user",
        )
        if not prepared.parsed.ok or prepared.parsed.no_result:
            raise bad_request("invalid_value", "Value could not be read", index=index)
        prepared_items.append((item, prepared))
    report = LabReport(
        person_id=body.person_id,
        document_id=body.document_id,
        provider_id=body.provider_id,
        lab_name=body.lab_name,
        note=body.note,
        source="manual",
        created_by=user.id,
    )
    session.add(report)
    session.flush()
    now = utcnow()
    for index, (item, prepared) in enumerate(prepared_items):
        write_value(
            session,
            person_id=body.person_id,
            prepared=prepared,
            day=body.collected_on,
            source="manual",
            source_ref=f"labs:manual:{report.id}:{index}",
            verified_at=now,
            report=report,
            raw_value=item.value,
            raw_unit=item.unit,
            raw_reference=item.reference,
            raw_flag=item.flag,
            document_id=body.document_id,
            created_by=user.id,
        )
    session.flush()
    update_report_dates(session, report)
    session.commit()
    return _report_detail(session, report, lang=_lang(session, user))


# --- CSV import ------------------------------------------------------------------------------------
def _csv_context(session: Session, user: User, person_id: str, document_id: str | None) -> CaptureContext:
    text = get_document_text(session, document_id) if document_id else None
    return CaptureContext(
        person_id=person_id,
        user=user,
        document_id=document_id,
        document_text=text,
        lang=_lang(session, user),
        today=date.today(),
        extra={"method": "parser"},
        session=session,
    )


@router.post("/import/csv", response_model=CsvPreview | CsvImportResult)
async def import_csv(
    user: CurrentUser,
    session: SessionDep,
    file: UploadFile = File(...),
    person_id: str = Form(...),
    mode: str = Form("preview"),
    mapping: str | None = Form(None),
    delimiter: str | None = Form(None),
    lab_name: str | None = Form(None),
    document_id: str | None = Form(None),
) -> CsvPreview | CsvImportResult:
    """CSV (``Labor-CSV`` format or generic with column mapping). ``mode=preview`` returns the normalised
    items and checks without saving; ``mode=capture`` creates a capture in status ``review`` (apply via
    ``POST /api/v1/capture/{id}/apply`` after the human check)."""
    require_person_access(session, user, person_id, write=mode == "capture")
    if mode not in ("preview", "capture"):
        raise bad_request("invalid_mode", "mode must be preview or capture")
    _check_links(session, person_id, document_id, None)
    data = await file.read()
    try:
        parsed = parse_csv(data, delimiter=delimiter or None)
        chosen = parsed.mapping
        if mapping:
            try:
                chosen = CsvMapping.model_validate(json.loads(mapping))
            except (ValueError, ValidationError) as exc:
                raise bad_request("invalid_mapping", "Column mapping is not valid") from exc
        if chosen is None or (not chosen.value_columns and chosen.value is None):
            if mode == "capture":
                raise CsvError("no_value_column", "No value column mapped")
            payload, warnings = LabReportPayload(source="csv", items=[]), ["mapping_required"]
        else:
            payload, warnings = build_payload(parsed, chosen, lab_name=lab_name or None)
    except CsvError as exc:
        raise ApiError(400, exc.code, str(exc)) from exc
    ctx = _csv_context(session, user, person_id, document_id)
    normalized = normalize_payload(payload, session, ctx)
    checks = item_checks(normalized, lab_codes(session), ctx, session)
    if mode == "preview":
        return CsvPreview(
            format=parsed.format,  # type: ignore[arg-type]
            delimiter=parsed.delimiter,
            encoding=parsed.encoding,
            headers=parsed.headers,
            mapping=chosen,
            ignored_columns=parsed.ignored,
            row_count=len(parsed.rows),
            dates=payload_dates(normalized),
            payload=normalized.model_dump(mode="json"),
            checks=checks,
            warnings=warnings,
        )
    if not normalized.items:
        raise bad_request("no_values", "The CSV contains no values")
    capture = Capture(
        person_id=person_id,
        document_id=document_id,
        module=SCHEMA.module,
        kind=SCHEMA.kind,
        schema_version=SCHEMA.schema_version,
        payload_json=normalized.model_dump(mode="json"),
        checks_json=[c.model_dump(mode="json") for c in checks],
        status="review",
        method="parser",
        created_by=user.id,
    )
    session.add(capture)
    session.commit()
    return CsvImportResult(capture_id=capture.id, item_count=len(normalized.items), status=capture.status)
