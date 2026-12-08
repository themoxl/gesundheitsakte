"""Apple Health ``export.xml`` streaming import (plan.md §9): upload ``export.zip`` or ``export.xml`` -> job.

The file can be several GB, so it is read with ``defusedxml`` ``iterparse`` and every top-level element is
cleared after use. Blood-pressure ``Correlation`` elements become one panel (``group_id``); the systolic and
diastolic ``Record`` elements Apple also lists on their own are skipped when they belong to a correlation and
paired by time otherwise. Dedupe: ``source_ref`` = hash of the record attributes (per source) and code +
second + value across sources. Progress is committed every few thousand elements.
"""

from __future__ import annotations

import hashlib
import io
import logging
import zipfile
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import IO, Any
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.jobs.contract import JobContext, PermanentJobError
from app.core.observations.models import Observation, ObservationCode
from app.core.observations.service import normalize_unit
from app.core.observations.units import convert
from app.db import session_settings, utcnow
from app.modules.vitals.models import VitalsImport
from app.modules.vitals.service import CATEGORY, as_utc, to_seconds
from app.modules.vitals.types import DIASTOLIC, SYSTOLIC, VITAL_TYPES, type_for_code

log = logging.getLogger(__name__)

SOURCE = "integration:apple-health"
JOB_TYPE = "vitals.apple_health_import"
PROGRESS_EVERY = 5000
FLUSH_EVERY = 1000

HK_TYPES: dict[str, str] = {
    "HKQuantityTypeIdentifierHeartRate": "heart_rate",
    "HKQuantityTypeIdentifierRestingHeartRate": "heart_rate_resting",
    "HKQuantityTypeIdentifierBodyMass": "body_weight",
    "HKQuantityTypeIdentifierBodyTemperature": "body_temperature",
    "HKQuantityTypeIdentifierOxygenSaturation": "oxygen_saturation",
    "HKQuantityTypeIdentifierRespiratoryRate": "respiratory_rate",
    "HKQuantityTypeIdentifierHeight": "body_height",
    "HKQuantityTypeIdentifierBodyMassIndex": "bmi",
    "HKQuantityTypeIdentifierBloodPressureSystolic": SYSTOLIC,
    "HKQuantityTypeIdentifierBloodPressureDiastolic": DIASTOLIC,
}
BP_CORRELATION = "HKCorrelationTypeIdentifierBloodPressure"
HK_UNITS: dict[str, str | None] = {
    "count/min": "/min",
    "count": None,
    "degC": "Cel",
    "degF": "[degF]",
    "mmHg": "mm[Hg]",
}
SELECTABLE_TYPES = (
    "bp",
    "pulse",
    "resting_pulse",
    "weight",
    "temperature",
    "spo2",
    "respiratory_rate",
    "height",
    "bmi",
)


class ExportNotFound(ValueError):
    pass


class _Counting(io.RawIOBase):
    """Read-only stream wrapper that counts bytes (progress)."""

    def __init__(self, inner: IO[bytes]) -> None:
        self.inner = inner
        self.count = 0

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        chunk = self.inner.read(size)
        self.count += len(chunk)
        return chunk

    def readinto(self, buffer: Any) -> int:
        chunk = self.read(len(buffer))
        buffer[: len(chunk)] = chunk
        return len(chunk)


def pick_export_member(names: Iterable[zipfile.ZipInfo]) -> zipfile.ZipInfo:
    """``apple_health_export/export.xml`` (localised names like ``Export.xml``/``exportieren.xml`` too)."""
    candidates = [
        info
        for info in names
        if info.filename.lower().endswith(".xml")
        and "export_cda" not in info.filename.lower()
        and not info.filename.lower().startswith(("__macosx", "apple_health_export/electrocardiograms"))
        and "/workout-routes/" not in info.filename.lower()
    ]
    if not candidates:
        raise ExportNotFound("no export xml in archive")
    preferred = [c for c in candidates if Path(c.filename).name.lower() in ("export.xml", "exportieren.xml")]
    return max(preferred or candidates, key=lambda info: info.file_size)


def parse_hk_date(text: str | None) -> datetime | None:
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return to_seconds(datetime.strptime(text, fmt))
        except ValueError:
            continue
    return None


def _ref(attrib: dict[str, str]) -> str:
    raw = "|".join(attrib.get(k, "") for k in ("type", "startDate", "endDate", "value", "unit", "sourceName"))
    return "ah:" + hashlib.sha256(raw.encode()).hexdigest()[:40]


class BulkWriter:
    """Fast idempotent writer for large imports: preloads existing refs/keys of the person once."""

    def __init__(self, session: Session, person_id: str, source: str, codes: Iterable[str]) -> None:
        self.session = session
        self.person_id = person_id
        self.source = source
        code_list = list(codes)
        self.codes = {
            c.id: c for c in session.scalars(select(ObservationCode).where(ObservationCode.id.in_(code_list)))
        }
        self.refs: set[str] = {
            ref
            for ref in session.scalars(
                select(Observation.source_ref).where(
                    Observation.person_id == person_id,
                    Observation.source == source,
                    Observation.source_ref.is_not(None),
                )
            )
            if ref is not None
        }
        self.keys: set[tuple[str, datetime, float]] = {
            (code, as_utc(at), round(value, 3))
            for code, at, value in session.execute(
                select(Observation.code, Observation.effective_at, Observation.value_canonical).where(
                    Observation.person_id == person_id,
                    Observation.code.in_(code_list),
                    Observation.value_canonical.is_not(None),
                )
            )
            if code is not None and value is not None
        }
        self.units: dict[str, str] = {}
        self.created = self.duplicates = self.rejected = 0
        self._pending = 0
        self.now = utcnow()

    def _unit(self, raw: str | None, code: ObservationCode) -> str:
        key = raw or ""
        if key not in self.units:
            mapped = HK_UNITS.get(key, key) if key in HK_UNITS else key
            self.units[key] = (normalize_unit(self.session, mapped) if mapped else None) or code.canonical_unit or ""
        return self.units[key] or code.canonical_unit or ""

    def is_known(self, ref: str) -> bool:
        return ref in self.refs

    def add(
        self,
        code_id: str,
        value: float,
        unit: str | None,
        at: datetime,
        ref: str,
        *,
        group_id: str | None = None,
        device: str | None = None,
    ) -> str:
        if ref in self.refs:
            self.duplicates += 1
            return "duplicate"
        code = self.codes.get(code_id)
        if code is None:
            self.rejected += 1
            return "rejected"
        unit_norm = self._unit(unit, code)
        canonical_unit = code.canonical_unit or unit_norm
        canonical = convert(value, unit_norm, canonical_unit) if unit_norm != canonical_unit else value
        if canonical is None or (
            (code.plausible_min is not None and canonical < code.plausible_min)
            or (code.plausible_max is not None and canonical > code.plausible_max)
        ):
            self.rejected += 1
            return "rejected"
        key = (code_id, at, round(canonical, 3))
        if key in self.keys:
            self.duplicates += 1
            self.refs.add(ref)
            return "duplicate"
        self.session.add(
            Observation(
                person_id=self.person_id,
                category=CATEGORY,
                code=code_id,
                loinc=code.loinc,
                value_num=value,
                unit=unit_norm,
                value_canonical=round(canonical, 6),
                unit_canonical=code.canonical_unit,
                effective_at=at,
                group_id=group_id,
                context_json={"adapter": "apple-health"},
                source=self.source,
                source_ref=ref,
                device=device[:120] if device else None,
                verified_at=self.now,
            )
        )
        self.keys.add(key)
        self.refs.add(ref)
        self.created += 1
        self._pending += 1
        if self._pending >= FLUSH_EVERY:
            self.session.flush()
            self._pending = 0
        return "created"

    def flush(self) -> None:
        self.session.flush()
        self._pending = 0


def _value(attrib: dict[str, str], code_id: str) -> float | None:
    try:
        value = float(attrib.get("value", ""))
    except ValueError:
        return None
    if code_id == "oxygen_saturation" and attrib.get("unit") == "%" and value <= 1.0:
        value *= 100  # Apple stores SpO2 as a fraction with unit "%"
    return value


def import_export(
    session: Session,
    person_id: str,
    stream: IO[bytes],
    *,
    types: Iterable[str] = SELECTABLE_TYPES,
    total_bytes: int | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Stream-parse an Apple Health export and write observations. Caller commits at the end."""
    selected = {VITAL_TYPES[t].slug for t in types if t in VITAL_TYPES}
    wanted_codes = {
        code: hk
        for hk, code in HK_TYPES.items()
        if (vtype := type_for_code(code)) is not None and vtype.slug in selected
    }
    writer = BulkWriter(session, person_id, SOURCE, set(wanted_codes) | {SYSTOLIC, DIASTOLIC})
    reader = _Counting(stream)
    standalone: dict[tuple[str, str], dict[str, tuple[float, str | None, dict[str, str]]]] = {}
    elements = skipped = 0

    def report() -> None:
        if progress is not None:
            progress(
                {
                    "elements": elements,
                    "bytes": reader.count,
                    "totalBytes": total_bytes,
                    "created": writer.created,
                    "duplicates": writer.duplicates,
                    "rejected": writer.rejected,
                }
            )

    def write_bp(sys_attrib: dict[str, str], dia_attrib: dict[str, str], group_seed: str) -> None:
        systolic, diastolic = _value(sys_attrib, SYSTOLIC), _value(dia_attrib, DIASTOLIC)
        at = parse_hk_date(sys_attrib.get("startDate"))
        if systolic is None or diastolic is None or at is None:
            writer.rejected += 1
            return
        group_id = hashlib.sha256(f"ahbp|{group_seed}".encode()).hexdigest()[:32]
        device = sys_attrib.get("sourceName")
        writer.add(SYSTOLIC, systolic, sys_attrib.get("unit"), at, _ref(sys_attrib), group_id=group_id, device=device)
        writer.add(DIASTOLIC, diastolic, dia_attrib.get("unit"), at, _ref(dia_attrib), group_id=group_id, device=device)

    def handle_record(attrib: dict[str, str]) -> None:
        nonlocal skipped
        code_id = HK_TYPES.get(attrib.get("type", ""))
        if code_id is None:
            skipped += 1
            return
        if code_id in (SYSTOLIC, DIASTOLIC):
            if "bp" in selected:
                key = (attrib.get("startDate", ""), attrib.get("sourceName", ""))
                value = _value(attrib, code_id)
                if value is not None:
                    standalone.setdefault(key, {})[code_id] = (value, attrib.get("unit"), dict(attrib))
            return
        if code_id not in wanted_codes:
            skipped += 1
            return
        value, at = _value(attrib, code_id), parse_hk_date(attrib.get("startDate"))
        if value is None or at is None:
            writer.rejected += 1
            return
        unit = attrib.get("unit")
        if code_id == "bmi" and unit == "count":
            unit = None
        writer.add(code_id, value, unit, at, _ref(attrib), device=attrib.get("sourceName"))

    def handle_correlation(element: Element) -> None:
        if element.get("type") != BP_CORRELATION or "bp" not in selected:
            return
        parts: dict[str, dict[str, str]] = {}
        for child in element.iter("Record"):
            code_id = HK_TYPES.get(child.get("type", ""))
            if code_id in (SYSTOLIC, DIASTOLIC):
                parts[code_id] = dict(child.attrib)
        if SYSTOLIC in parts and DIASTOLIC in parts:
            seed = "|".join(element.get(k, "") for k in ("startDate", "endDate", "sourceName"))
            write_bp(parts[SYSTOLIC], parts[DIASTOLIC], seed)

    depth = 0
    root: Element | None = None
    for event, element in iterparse(reader, events=("start", "end")):
        if event == "start":
            if root is None:
                root = element
            depth += 1
            continue
        depth -= 1
        if depth != 1 or root is None:
            continue
        if element.tag == "Record":
            handle_record(dict(element.attrib))
        elif element.tag == "Correlation":
            handle_correlation(element)
        root.clear()
        elements += 1
        if elements % PROGRESS_EVERY == 0:
            writer.flush()
            report()
    if root is None:
        raise ExportNotFound("empty document")
    # Records Apple lists outside the correlations: skip those already written, pair the rest by time
    for (start, source_name), parts in standalone.items():
        if SYSTOLIC in parts and DIASTOLIC in parts:
            sys_attrib, dia_attrib = parts[SYSTOLIC][2], parts[DIASTOLIC][2]
            if writer.is_known(_ref(sys_attrib)) and writer.is_known(_ref(dia_attrib)):
                writer.duplicates += 2
                continue
            write_bp(sys_attrib, dia_attrib, f"{start}|{source_name}|standalone")
        else:
            writer.rejected += 1  # half a blood pressure is not a measurement
    writer.flush()
    report()
    return {
        "elements": elements,
        "created": writer.created,
        "duplicates": writer.duplicates,
        "rejected": writer.rejected,
        "skipped": skipped,
    }


def open_export(path: Path) -> tuple[IO[bytes], int, Callable[[], None]]:
    """Open ``export.xml`` from a file or ZIP. Returns ``(stream, uncompressed size, close)``."""
    if zipfile.is_zipfile(path):
        archive = zipfile.ZipFile(path)
        try:
            member = pick_export_member(archive.infolist())
        except ExportNotFound:
            archive.close()
            raise
        stream = archive.open(member)

        def close_zip() -> None:
            stream.close()
            archive.close()

        return stream, member.file_size, close_zip
    handle = path.open("rb")
    return handle, path.stat().st_size, handle.close


def upload_dir(session: Session, person_id: str) -> Path:
    directory = session_settings(session).derived_dir / person_id / "vitals" / "imports"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def run_import_job(ctx: JobContext) -> dict[str, Any] | None:
    """Job ``vitals.apple_health_import``: payload ``{"import_id": ...}``."""
    session = ctx.session
    record = session.get(VitalsImport, str(ctx.payload.get("import_id", "")))
    if record is None:
        raise PermanentJobError("import record not found")
    record_id = record.id
    options = record.options or {}
    path = upload_dir(session, record.person_id) / str(options.get("file", ""))
    if not options.get("file") or not path.is_file():
        record.status, record.error, record.finished_at = "failed", "upload missing", utcnow()
        session.commit()
        raise PermanentJobError("upload missing")
    record.status = "running"
    session.commit()

    def progress(state: dict[str, Any]) -> None:
        record.progress = state
        record.created_count = int(state.get("created", 0))
        record.duplicate_count = int(state.get("duplicates", 0))
        record.rejected_count = int(state.get("rejected", 0))
        session.commit()

    try:
        stream, total, close = open_export(path)
    except (zipfile.BadZipFile, ExportNotFound, OSError) as exc:
        record.status, record.error, record.finished_at = "failed", type(exc).__name__, utcnow()
        session.commit()
        raise PermanentJobError("export not readable") from exc
    try:
        result = import_export(
            session,
            record.person_id,
            stream,
            types=options.get("types") or SELECTABLE_TYPES,
            total_bytes=total,
            progress=progress,
        )
    except (ParseError, DefusedXmlException, ExportNotFound, zipfile.BadZipFile, EOFError) as exc:
        session.rollback()
        failed = session.get(VitalsImport, record_id)
        if failed is not None:
            failed.status, failed.error, failed.finished_at = (
                "failed",
                f"invalid export ({type(exc).__name__})",
                utcnow(),
            )
            session.commit()
        raise PermanentJobError("invalid export file") from exc
    finally:
        close()
    record.status = "done"
    record.created_count = result["created"]
    record.duplicate_count = result["duplicates"]
    record.rejected_count = result["rejected"]
    record.progress = {**(record.progress or {}), **result, "bytes": total, "totalBytes": total}
    record.finished_at = utcnow()
    record.error = None
    session.commit()
    path.unlink(missing_ok=True)
    log.info("Apple Health import %s done", record.id)
    return result
