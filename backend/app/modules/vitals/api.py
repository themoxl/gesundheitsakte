"""Router of the vitals module, mounted at ``/api/v1/vitals``.

Measurements are core observations; ids are the BP ``group_id`` or the observation id. Static paths are
declared before ``/{...}`` paths so they are never shadowed.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.auth import AdminUser, CurrentUser, ReadablePerson, User, require_person_access
from app.core.jobs.models import Job
from app.core.jobs.service import enqueue
from app.core.observations.models import Observation, ObservationCode
from app.core.persons.models import Person
from app.db import SessionDep, new_id, utcnow
from app.errors import ApiError, bad_request, conflict, not_found
from app.modules.vitals import apple_health, service, tabular
from app.modules.vitals.models import VitalsHaMapping, VitalsImport
from app.modules.vitals.schemas import (
    Bucket,
    ComponentRead,
    HaMappingCreate,
    HaMappingRead,
    HaMappingUpdate,
    ImportCounts,
    ImportPreviewRead,
    ImportRead,
    ImportRowRead,
    MeasurementCreate,
    MeasurementRead,
    MeasurementUpdate,
    SeriesComponentRead,
    SeriesPointRead,
    TypeOverviewRead,
    VitalsSeriesRead,
    VitalTypeRead,
)
from app.modules.vitals.types import VITAL_CODES, VITAL_TYPES, VitalType, vital_type
from app.schemas import Page

router = APIRouter()

TABLE_MAX_BYTES = 20 * 1024 * 1024
PREVIEW_ROWS = 200
TABLE_SOURCE = "csv"  # plan.md §6: manual | csv | document | integration:<name>


# --- helpers ---------------------------------------------------------------------------------------
def _vtype(slug: str) -> VitalType:
    vtype = vital_type(slug)
    if vtype is None:
        raise bad_request("unknown_type", "Unknown vital type")
    return vtype


def measurement_read(measurement: service.Measurement) -> MeasurementRead:
    primary = measurement.primary
    context = primary.context_json
    observations = measurement.observations
    return MeasurementRead(
        id=measurement.id,
        person_id=measurement.person_id,
        type=measurement.vtype.slug,
        at=measurement.at,
        values=measurement.values,
        unit=measurement.vtype.unit,
        units={k: o.unit_canonical for k, o in observations.items()},
        raw_values={k: o.value_num for k, o in observations.items()},
        raw_units={k: o.unit for k, o in observations.items()},
        observation_ids={k: o.id for k, o in observations.items()},
        source=primary.source,
        source_ref=primary.source_ref,
        device=primary.device,
        note=primary.note,
        context=context,
        verified=measurement.verified,
        import_id=str(context.get("import_id")) if isinstance(context, dict) and context.get("import_id") else None,
        created_at=primary.created_at,
    )


def _load(session: Session, user: User, measurement_id: str, *, write: bool) -> service.Measurement:
    measurement = service.get_measurement(session, measurement_id)
    if measurement is None:
        raise not_found("measurement")
    require_person_access(session, user, measurement.person_id, write=write)
    return measurement


def _raise_for(errors: list[str]) -> ApiError:
    first = errors[0] if errors else "invalid_value:value"
    code, _, component = first.partition(":")
    code = {"missing": "missing_component"}.get(code, code)
    return bad_request(code, "Measurement rejected", component=component or None)


def _import_read(session: Session, record: VitalsImport) -> ImportRead:
    state = record.status
    error = record.error
    if state in ("queued", "running") and record.job_id:
        job = session.get(Job, record.job_id)
        if job is not None and job.status in ("failed", "cancelled"):
            state, error = "failed", error or "job failed"
    return ImportRead(
        id=record.id,
        person_id=record.person_id,
        kind=record.kind,
        filename=record.filename,
        file_format=record.file_format,
        layout=record.layout,
        status=state,  # type: ignore[arg-type]
        created_count=record.created_count,
        duplicate_count=record.duplicate_count,
        rejected_count=record.rejected_count,
        progress=record.progress,
        job_id=record.job_id,
        error=error,
        created_at=record.created_at,
        finished_at=record.finished_at,
    )


# --- types and overview ----------------------------------------------------------------------------
@router.get("/types", response_model=list[VitalTypeRead])
def list_types(_user: CurrentUser, session: SessionDep) -> list[VitalTypeRead]:
    codes = {c.id: c for c in session.scalars(select(ObservationCode).where(ObservationCode.id.in_(VITAL_CODES)))}
    out = []
    for vtype in sorted(VITAL_TYPES.values(), key=lambda t: t.order):
        head = codes.get(vtype.code)
        components = []
        for component in vtype.components:
            code = codes.get(component.code)
            components.append(
                ComponentRead(
                    key=component.key,
                    code=component.code,
                    required=component.required,
                    unit=code.canonical_unit if code else None,
                    names=dict(code.names) if code else {"de": component.code, "en": component.code},
                    plausible_min=code.plausible_min if code else None,
                    plausible_max=code.plausible_max if code else None,
                    decimals=code.decimals if code else None,
                )
            )
        out.append(
            VitalTypeRead(
                slug=vtype.slug,
                code=vtype.code,
                unit=vtype.unit,
                names=dict(head.names) if head else {"de": vtype.slug, "en": vtype.slug},
                icon=vtype.icon,
                order=vtype.order,
                available=head is not None and all(c.code in codes for c in vtype.components),
                components=components,
            )
        )
    return out


@router.get("/overview", response_model=list[TypeOverviewRead])
def get_overview(person: ReadablePerson, session: SessionDep) -> list[TypeOverviewRead]:
    return [
        TypeOverviewRead(
            type=item.vtype.slug,
            code=item.vtype.code,
            unit=item.vtype.unit,
            count=item.count,
            latest=measurement_read(item.latest) if item.latest else None,
        )
        for item in service.overview(session, person.id)
    ]


@router.get("/series", response_model=VitalsSeriesRead)
def get_series(
    person: ReadablePerson,
    session: SessionDep,
    type: str,
    bucket: Bucket = "raw",
    date_from: date | None = None,
    date_to: date | None = None,
    tz: str | None = None,
) -> VitalsSeriesRead:
    """Chart data in canonical units, only verified values. Buckets use local days/ISO weeks/months."""
    vtype = _vtype(type)
    components, truncated = service.series(
        session, person.id, vtype, bucket=bucket, date_from=date_from, date_to=date_to, tz=service.zone(tz)
    )
    return VitalsSeriesRead(
        type=vtype.slug,
        person_id=person.id,
        unit=vtype.unit,
        bucket=bucket,
        truncated=truncated,
        components=[
            SeriesComponentRead(
                key=c.key,
                code=c.code,
                points=[SeriesPointRead(t=p.t, v=p.v, min=p.min, max=p.max, n=p.n, id=p.id) for p in c.points],
            )
            for c in components
        ],
    )


# --- measurements ----------------------------------------------------------------------------------
@router.get("/measurements", response_model=Page[MeasurementRead])
def list_measurements(
    person: ReadablePerson,
    session: SessionDep,
    type: str,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(100, ge=1, le=2000),
    offset: int = Query(0, ge=0),
) -> Page[MeasurementRead]:
    items, total = service.list_measurements(
        session, person.id, _vtype(type), date_from=date_from, date_to=date_to, limit=limit, offset=offset
    )
    return Page(items=[measurement_read(m) for m in items], total=total)


@router.post("/measurements", response_model=MeasurementRead, status_code=status.HTTP_201_CREATED)
def create_measurement(
    body: MeasurementCreate, user: CurrentUser, session: SessionDep, response: Response
) -> MeasurementRead:
    """Quick capture / manual entry (source ``manual``, verified). An identical measurement is returned
    unchanged with status 200 (idempotent)."""
    require_person_access(session, user, body.person_id, write=True)
    vtype = _vtype(body.type)
    units: dict[str, str | None] | None = {"value": body.unit} if not vtype.is_panel and body.unit else None
    outcome = service.record_measurement(
        session,
        person_id=body.person_id,
        vtype=vtype,
        at=body.at,
        values=body.values,
        units=units,
        source="manual",
        device=body.device,
        note=body.note,
        context=body.context,
        created_by=user.id,
    )
    if outcome.status == "rejected" or outcome.measurement_id is None:
        session.rollback()
        raise _raise_for(outcome.errors)
    session.commit()
    if outcome.status == "duplicate":
        response.status_code = status.HTTP_200_OK
    measurement = service.get_measurement(session, outcome.measurement_id)
    if measurement is None:  # pragma: no cover - just written
        raise not_found("measurement")
    return measurement_read(measurement)


@router.get("/measurements/{measurement_id}", response_model=MeasurementRead)
def get_measurement(measurement_id: str, user: CurrentUser, session: SessionDep) -> MeasurementRead:
    return measurement_read(_load(session, user, measurement_id, write=False))


@router.patch("/measurements/{measurement_id}", response_model=MeasurementRead)
def update_measurement(
    measurement_id: str, body: MeasurementUpdate, user: CurrentUser, session: SessionDep
) -> MeasurementRead:
    measurement = _load(session, user, measurement_id, write=True)
    vtype = measurement.vtype
    changes = body.model_dump(exclude_unset=True, by_alias=False)
    observations = dict(measurement.observations)
    if changes.get("at") is not None:
        for observation in observations.values():
            observation.effective_at = service.to_seconds(changes["at"])
    if "values" in changes and changes["values"] is not None:
        group_id = next((o.group_id for o in observations.values() if o.group_id), None)
        for key, value in changes["values"].items():
            component = vtype.component(key)
            if component is None:
                raise bad_request("unknown_component", "Unknown component", component=key)
            existing = observations.get(key)
            if value is None:
                if component.required:
                    raise bad_request("missing_component", "Required component", component=key)
                if existing is not None:
                    session.delete(existing)
                    observations.pop(key)
                continue
            code = session.get(ObservationCode, component.code)
            if code is None:
                raise bad_request("unknown_code", "Code missing in catalog", component=key)
            unit = body.unit if (body.unit and not vtype.is_panel) else (existing.unit if existing else None)
            try:
                prepared = service.prepare_value(session, code, key, float(value), unit)
            except service.MeasurementError as exc:
                raise bad_request(exc.code, "Measurement rejected", component=key) from exc
            if existing is None:
                if vtype.is_panel and group_id is None:
                    group_id = new_id()
                    for observation in observations.values():
                        observation.group_id = group_id
                primary = measurement.primary
                existing = Observation(
                    person_id=measurement.person_id,
                    category=service.CATEGORY,
                    code=code.id,
                    loinc=code.loinc,
                    effective_at=primary.effective_at,
                    group_id=group_id,
                    source=primary.source,
                    device=primary.device,
                    verified_at=utcnow(),
                    created_by=user.id,
                )
                session.add(existing)
                observations[key] = existing
            existing.value_num = prepared.value
            existing.unit = prepared.unit
            existing.value_canonical = prepared.canonical
            existing.unit_canonical = code.canonical_unit
    if "note" in changes:
        primary = observations.get(vtype.primary.key) or next(iter(observations.values()))
        primary.note = changes["note"]
    if "context" in changes:
        for observation in observations.values():
            observation.context_json = changes["context"]
    session.commit()
    reloaded = service.get_measurement(session, measurement.id) or service.get_measurement(
        session, next(iter(observations.values())).id
    )
    if reloaded is None:  # pragma: no cover
        raise not_found("measurement")
    return measurement_read(reloaded)


@router.delete("/measurements/{measurement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_measurement(measurement_id: str, user: CurrentUser, session: SessionDep) -> None:
    measurement = _load(session, user, measurement_id, write=True)
    for observation in measurement.observations.values():
        session.delete(observation)
    session.commit()


# --- table import ----------------------------------------------------------------------------------
def _read_upload(file: UploadFile) -> tuple[str, str, list[tabular.Sheet]]:
    data = file.file.read(TABLE_MAX_BYTES + 1)
    if len(data) > TABLE_MAX_BYTES:
        raise ApiError(413, "file_too_large", "Table files are limited to 20 MB")
    if not data:
        raise bad_request("empty_file", "The file is empty")
    filename = (file.filename or "import")[:255]
    try:
        file_format, sheets = tabular.read_workbook(data, filename)
    except tabular.TableError as exc:
        raise bad_request(exc.code, "The file could not be read as a table") from exc
    return filename, file_format, sheets


def _options(raw: str | None) -> tabular.ImportOptions:
    if not raw:
        return tabular.ImportOptions()
    try:
        return tabular.ImportOptions.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise bad_request("invalid_options", "Import options are invalid") from exc


def _prepare(sheets: list[tabular.Sheet], options: tabular.ImportOptions) -> tuple[tabular.Sheet, tabular.Detection]:
    sheet = next((s for s in sheets if s.name == options.sheet), sheets[0])
    detection = tabular.detect(sheet, options.header_row)
    options.sheet = sheet.name
    if options.header_row is None:
        options.header_row = detection.header_row
    if options.columns is None:
        options.columns = detection.columns
    detection.layout = tabular.detect_layout(options.columns)
    return sheet, detection


def _row_read(row: tabular.ImportRow) -> ImportRowRead:
    return ImportRowRead(
        row=row.row,
        slot=row.slot,
        type=row.type,
        at=row.at,
        values=row.values,
        units=row.units,
        note=row.note,
        device=row.device,
        errors=row.errors,
        status=row.status,
        duplicate_of=row.duplicate_of,
    )


def _sample(sheet: tabular.Sheet, header_row: int, width: int) -> list[list[str | None]]:
    out = []
    for row in sheet.rows[header_row + 1 : header_row + 6]:
        out.append([tabular.cell_text(row[i]) if i < len(row) else None for i in range(width)])
    return out


@router.post("/import/preview", response_model=ImportPreviewRead)
def preview_import(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    options: Annotated[str | None, Form()] = None,
) -> ImportPreviewRead:
    """Detect layout and mapping, normalise and flag duplicates/errors. Writes nothing."""
    person = require_person_access(session, user, person_id, write=True)
    filename, file_format, sheets = _read_upload(file)
    opts = _options(options)
    sheet, detection = _prepare(sheets, opts)
    try:
        rows = tabular.normalize(session, sheet, opts, person.id)
    except ValueError as exc:
        raise bad_request("invalid_options", "Import options are invalid") from exc
    counts = ImportCounts(total=len(rows))
    for row in rows:
        setattr(counts, row.status, getattr(counts, row.status) + 1)
    return ImportPreviewRead(
        filename=filename,
        file_format=file_format,
        sheets=[s.name for s in sheets],
        sheet=sheet.name,
        header_row=opts.header_row or 0,
        headers=detection.headers,
        sample=_sample(sheet, opts.header_row or 0, len(detection.headers)),
        layout=detection.layout,
        options=opts,
        rows=[_row_read(r) for r in rows[:PREVIEW_ROWS]],
        counts=counts,
    )


@router.post("/import/commit", response_model=ImportRead, status_code=status.HTTP_201_CREATED)
def commit_import(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    options: Annotated[str | None, Form()] = None,
) -> ImportRead:
    """Write all ``new`` rows (source ``csv``). Rows already present (any source) are skipped."""
    person = require_person_access(session, user, person_id, write=True)
    filename, file_format, sheets = _read_upload(file)
    opts = _options(options)
    sheet, detection = _prepare(sheets, opts)
    try:
        rows = tabular.normalize(session, sheet, opts, person.id)
    except ValueError as exc:
        raise bad_request("invalid_options", "Import options are invalid") from exc
    record = VitalsImport(
        person_id=person.id,
        kind="table",
        filename=filename,
        file_format=file_format,
        layout=detection.layout,
        status="done",
        options=opts.model_dump(mode="json"),
        created_by=user.id,
    )
    session.add(record)
    session.flush()
    created = duplicates = rejected = 0
    for row in rows:
        if row.status == "duplicate":
            duplicates += 1
            continue
        if row.status == "error" or row.at is None:
            rejected += 1
            continue
        outcome = service.record_measurement(
            session,
            person_id=person.id,
            vtype=VITAL_TYPES[row.type],
            at=row.at,
            values=row.values,
            units={k: tabular._unit(v) for k, v in row.units.items()},
            source=TABLE_SOURCE,
            device=row.device,
            note=row.note,
            context={"import_id": record.id, "row": row.row, **({"slot": row.slot} if row.slot else {})},
            created_by=user.id,
        )
        if outcome.status == "created":
            created += 1
        elif outcome.status == "duplicate":
            duplicates += 1
        else:
            rejected += 1
    record.created_count, record.duplicate_count, record.rejected_count = created, duplicates, rejected
    record.finished_at = utcnow()
    session.commit()
    return _import_read(session, record)


@router.post("/import/apple-health", response_model=ImportRead, status_code=status.HTTP_202_ACCEPTED)
def upload_apple_health(
    user: CurrentUser,
    session: SessionDep,
    person_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    types: Annotated[str | None, Form()] = None,
) -> ImportRead:
    """Store ``export.zip``/``export.xml`` and start the streaming import job ``vitals.apple_health_import``."""
    person = require_person_access(session, user, person_id, write=True)
    selected = [t.strip() for t in (types or "").split(",") if t.strip()] or list(apple_health.SELECTABLE_TYPES)
    if any(t not in apple_health.SELECTABLE_TYPES for t in selected):
        raise bad_request("unknown_type", "Unknown vital type")
    record_id = new_id()
    directory = apple_health.upload_dir(session, person.id)
    target = directory / f"{record_id}.upload"
    with target.open("wb") as out:
        shutil.copyfileobj(file.file, out, length=1024 * 1024)
    is_zip = zipfile.is_zipfile(target)
    try:
        if is_zip:
            with zipfile.ZipFile(target) as archive:
                apple_health.pick_export_member(archive.infolist())
        else:
            with target.open("rb") as handle:
                head = handle.read(4096).lstrip()
            if not head.startswith(b"<") or (b"HealthData" not in head and b"<!DOCTYPE" not in head):
                raise apple_health.ExportNotFound("not an Apple Health export")
    except (apple_health.ExportNotFound, zipfile.BadZipFile) as exc:
        target.unlink(missing_ok=True)
        raise bad_request("not_apple_health_export", "Expected export.zip or export.xml from Apple Health") from exc
    file_format = "zip" if is_zip else "xml"
    final = directory / f"{record_id}.{file_format}"
    target.replace(final)
    record = VitalsImport(
        id=record_id,
        person_id=person.id,
        kind="apple_health",
        filename=(file.filename or f"export.{file_format}")[:255],
        file_format=file_format,
        status="queued",
        options={"types": selected, "file": final.name},
        progress={"elements": 0, "bytes": 0, "totalBytes": None, "created": 0, "duplicates": 0, "rejected": 0},
        created_by=user.id,
    )
    session.add(record)
    session.flush()
    job = enqueue(
        session, apple_health.JOB_TYPE, {"import_id": record.id}, ("vitals_import", record.id), person_id=person.id
    )
    record.job_id = job.id
    session.commit()
    return _import_read(session, record)


@router.get("/imports", response_model=Page[ImportRead])
def list_imports(
    person: ReadablePerson,
    session: SessionDep,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> Page[ImportRead]:
    query = select(VitalsImport).where(VitalsImport.person_id == person.id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(VitalsImport.created_at.desc()).limit(limit).offset(offset))
    return Page(items=[_import_read(session, r) for r in rows], total=total)


def _load_import(session: Session, user: User, import_id: str, *, write: bool) -> VitalsImport:
    record = session.get(VitalsImport, import_id)
    if record is None:
        raise not_found("import")
    require_person_access(session, user, record.person_id, write=write)
    return record


@router.get("/imports/{import_id}", response_model=ImportRead)
def get_import(import_id: str, user: CurrentUser, session: SessionDep) -> ImportRead:
    return _import_read(session, _load_import(session, user, import_id, write=False))


@router.delete("/imports/{import_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_import(import_id: str, user: CurrentUser, session: SessionDep, delete_measurements: bool = False) -> None:
    """Remove the import record; with ``delete_measurements=true`` also the measurements of a table import."""
    record = _load_import(session, user, import_id, write=True)
    if record.status in ("queued", "running"):
        raise conflict("import_running", "The import is still running")
    if delete_measurements and record.kind == "table":
        session.execute(
            delete(Observation).where(
                Observation.person_id == record.person_id,
                Observation.source == TABLE_SOURCE,
                func.json_extract(Observation.context_json, "$.import_id") == record.id,
            )
        )
    session.delete(record)
    session.commit()


# --- Home Assistant mapping (admin) ----------------------------------------------------------------
def _check_mapping(session: Session, code: str | None, person_id: str | None) -> None:
    if code is not None and (code not in VITAL_CODES or session.get(ObservationCode, code) is None):
        raise bad_request("unknown_code", "Unknown vital code")
    if code in ("blood_pressure",):
        raise bad_request("unknown_code", "Map the systolic and diastolic sensors separately")
    if person_id is not None and session.get(Person, person_id) is None:
        raise not_found("person")


@router.get("/ha-mappings", response_model=list[HaMappingRead])
def list_ha_mappings(_admin: AdminUser, session: SessionDep) -> list[HaMappingRead]:
    rows = session.scalars(select(VitalsHaMapping).order_by(VitalsHaMapping.entity_id))
    return [HaMappingRead.model_validate(r) for r in rows]


@router.post("/ha-mappings", response_model=HaMappingRead, status_code=status.HTTP_201_CREATED)
def create_ha_mapping(body: HaMappingCreate, _admin: AdminUser, session: SessionDep) -> HaMappingRead:
    _check_mapping(session, body.code, body.person_id)
    if session.scalar(select(VitalsHaMapping).where(VitalsHaMapping.entity_id == body.entity_id)) is not None:
        raise conflict("mapping_exists", "This entity is already mapped")
    row = VitalsHaMapping(**body.model_dump(by_alias=False))
    session.add(row)
    session.commit()
    return HaMappingRead.model_validate(row)


@router.patch("/ha-mappings/{mapping_id}", response_model=HaMappingRead)
def update_ha_mapping(mapping_id: str, body: HaMappingUpdate, _admin: AdminUser, session: SessionDep) -> HaMappingRead:
    row = session.get(VitalsHaMapping, mapping_id)
    if row is None:
        raise not_found("mapping")
    changes: dict[str, Any] = body.model_dump(exclude_unset=True, by_alias=False)
    _check_mapping(session, changes.get("code"), changes.get("person_id"))
    for key, value in changes.items():
        if key == "code" and value is None:
            continue
        setattr(row, key, value)
    session.commit()
    return HaMappingRead.model_validate(row)


@router.delete("/ha-mappings/{mapping_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ha_mapping(mapping_id: str, _admin: AdminUser, session: SessionDep) -> None:
    row = session.get(VitalsHaMapping, mapping_id)
    if row is None:
        raise not_found("mapping")
    session.delete(row)
    session.commit()
