"""Local activity history import: recorded workout and sleep intervals only.

No activity is inferred from pulse, no sleep stages are guessed, and Apple Health's
``Me``, route coordinates, device identifiers or arbitrary metadata are not retained.
Each Apple sleep record is kept as its own labelled segment; overlapping records
are neither merged nor counted as a derived sleep duration.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO, Any, Literal
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

JournalImportFormat = Literal["apple-health", "health-connect"]
ActivityKind = Literal["sport", "sleep"]

MAX_APPLE_XML_BYTES = 1024 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 20_000
MAX_CANDIDATES = 100_000
MAX_DEPTH = 64

_SOURCES: dict[JournalImportFormat, str] = {
    "apple-health": "import:apple-health",
    "health-connect": "import:health-connect",
}
_ACTIVITY_LABELS = {
    "walking": "Gehen",
    "running": "Laufen",
    "cycling": "Radfahren",
    "swimming": "Schwimmen",
    "hiking": "Wandern",
    "yoga": "Yoga",
    "traditionalstrengthtraining": "Krafttraining",
    "functionalstrengthtraining": "Krafttraining",
    "strengthtraining": "Krafttraining",
}
_SLEEP_LABELS = {
    "HKCategoryValueSleepAnalysisInBed": "Schlafprotokoll: im Bett",
    "HKCategoryValueSleepAnalysisAwake": "Schlafprotokoll: wach",
    "HKCategoryValueSleepAnalysisAsleep": "Schlafabschnitt (ohne Stufe)",
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "Schlafabschnitt (ohne Stufe)",
    "HKCategoryValueSleepAnalysisAsleepCore": "Schlafabschnitt: Kernschlaf",
    "HKCategoryValueSleepAnalysisAsleepDeep": "Schlafabschnitt: Tiefschlaf",
    "HKCategoryValueSleepAnalysisAsleepREM": "Schlafabschnitt: REM",
}


class ActivityImportError(ValueError):
    """Invalid export. The message contains no export content."""


class ActivityImportLimit(ActivityImportError):
    """The upload exceeds a resource limit; no rows should be written."""


@dataclass(frozen=True, slots=True)
class ActivityCandidate:
    kind: ActivityKind
    title: str
    start_at: datetime | None
    end_at: datetime | None
    source: str
    source_ref: str | None
    details: dict[str, Any]
    error: str | None = None


@dataclass(slots=True)
class ActivityParseResult:
    candidates: list[ActivityCandidate]
    ignored_count: int = 0

    def add(self, candidate: ActivityCandidate) -> None:
        if len(self.candidates) >= MAX_CANDIDATES:
            raise ActivityImportLimit("too many activity records")
        self.candidates.append(candidate)


def activity_source(format: JournalImportFormat) -> str:
    return _SOURCES[format]


def _text(value: object, limit: int = 200) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()[:limit]
    # JSON exporters can emit unpaired surrogate escapes. They cannot be stored as UTF-8.
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value or None


def _type_value(value: object) -> str | int | None:
    if isinstance(value, int) and not isinstance(value, bool) and -(2**31) <= value < 2**31:
        return value
    return _text(value, 120)


def _time(value: object) -> datetime | None:
    """Require explicit dates with UTC offsets. Do not infer the recording timezone."""
    if not isinstance(value, str) or len(value) > 128:
        return None
    text = _text(value, 128)
    if text is None:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = datetime.strptime(text, "%Y-%m-%d %H:%M:%S %z")
        except ValueError:
            return None
    if moment.tzinfo is None or moment.utcoffset() is None:
        return None
    try:
        return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _fingerprint(prefix: str, parts: list[object]) -> str:
    key = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"{prefix}:{hashlib.sha256(key.encode()).hexdigest()}"


def _exercise_title(raw: str | int | None) -> str:
    if isinstance(raw, str):
        label = raw.removeprefix("HKWorkoutActivityType").removeprefix("EXERCISE_TYPE_")
        key = "".join(c for c in label.lower() if c.isalnum())
        return _ACTIVITY_LABELS.get(key, f"Training: {label}" if label else "Training")[:200]
    # Numeric exercise type enums are preserved as supplied, not guessed.
    return "Training"


def _candidate(
    kind: ActivityKind,
    title: str,
    start: object,
    end: object,
    source: str,
    details: dict[str, Any],
    identity: list[object],
    *,
    explicit_id: bool = False,
) -> ActivityCandidate:
    start_at, end_at = _time(start), _time(end)
    if start_at is None or end_at is None or end_at <= start_at:
        return ActivityCandidate(kind, title, start_at, end_at, source, None, details, "invalid_time_range")
    # If the source provides a stable record ID, use that rather than a mutable title or timestamps.
    # Otherwise use the exact UTC interval, type and provenance as the natural key.
    parts = identity if explicit_id else [*identity, start_at.isoformat(), end_at.isoformat()]
    ref = _fingerprint("ah" if source == _SOURCES["apple-health"] else "hc", parts)
    return ActivityCandidate(kind, title, start_at, end_at, source, ref, details)


def _apple_workout(attrib: dict[str, str]) -> ActivityCandidate:
    activity_type = _type_value(attrib.get("workoutActivityType"))
    details: dict[str, Any] = {"recordType": "Workout"}
    if activity_type is not None:
        details["activityType"] = activity_type
    # Preserve the export's reported duration and units, not an inferred calorie burn or fitness score.
    for key in ("duration", "durationUnit"):
        if (value := _text(attrib.get(key), 64)) is not None:
            details[key] = value
    identity: list[object] = ["Workout", activity_type, attrib.get("sourceName", "")]
    return _candidate(
        "sport",
        _exercise_title(activity_type),
        attrib.get("startDate"),
        attrib.get("endDate"),
        _SOURCES["apple-health"],
        details,
        identity,
    )


def _apple_sleep(attrib: dict[str, str]) -> ActivityCandidate:
    stage = _text(attrib.get("value"), 120)
    details: dict[str, Any] = {"recordType": "SleepAnalysis"}
    if stage is not None:
        details["reportedStage"] = stage
    return _candidate(
        "sleep",
        _SLEEP_LABELS.get(stage or "", "Schlafabschnitt (Angabe aus Export)"),
        attrib.get("startDate"),
        attrib.get("endDate"),
        _SOURCES["apple-health"],
        details,
        ["SleepAnalysis", stage, attrib.get("sourceName", "")],
    )


class _BoundedReader(io.RawIOBase):
    """Limit decompressed bytes while streaming, independent of ZIP metadata."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        self.stream, self.remaining = stream, limit

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        chunk = self.stream.read(self.remaining + 1 if size < 0 else min(size, self.remaining + 1))
        self.remaining -= len(chunk)
        if self.remaining < 0:
            raise ActivityImportLimit("export too large")
        return chunk

    def readinto(self, buffer: Any) -> int:
        chunk = self.read(len(buffer))
        buffer[: len(chunk)] = chunk
        return len(chunk)


def _parse_apple_xml(stream: IO[bytes]) -> ActivityParseResult:
    result = ActivityParseResult([])
    depth = 0
    root: Element | None = None
    # Health exports commonly include a DTD, but entity expansion and external entities are forbidden.
    for event, element in iterparse(
        _BoundedReader(stream, MAX_APPLE_XML_BYTES),
        events=("start", "end"),
        forbid_entities=True,
        forbid_external=True,
    ):
        if event == "start":
            depth += 1
            if depth > MAX_DEPTH:
                raise ActivityImportLimit("export nesting too deep")
            if root is None:
                if element.tag != "HealthData":
                    raise ActivityImportError("not an Apple Health export")
                root = element
            continue
        depth -= 1
        if depth == 1 and root is not None:
            if element.tag == "Workout":
                result.add(_apple_workout(dict(element.attrib)))
            elif element.tag == "Record" and element.get("type") == "HKCategoryTypeIdentifierSleepAnalysis":
                result.add(_apple_sleep(dict(element.attrib)))
            elif element.tag not in ("ExportDate", "Me"):
                result.ignored_count += 1
            # Free all top-level children to keep memory independent of unrelated vital records.
            root.clear()
        elif depth > 1:
            element.clear()
    if root is None:
        raise ActivityImportError("not an Apple Health export")
    return result


def _export_member(archive: zipfile.ZipFile) -> zipfile.ZipInfo:
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise ActivityImportLimit("too many archive entries")
    candidates = [
        info
        for info in infos
        if not info.is_dir()
        and info.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() in ("export.xml", "exportieren.xml")
        and not info.filename.lower().startswith("__macosx/")
    ]
    if not candidates:
        raise ActivityImportError("Apple Health export XML not found")
    # Do not extract archive paths. Open the selected named member in place.
    member = max(candidates, key=lambda info: info.file_size)
    if member.file_size > MAX_APPLE_XML_BYTES:
        raise ActivityImportLimit("export too large")
    return member


def _parse_apple(stream: IO[bytes]) -> ActivityParseResult:
    stream.seek(0, io.SEEK_END)
    if stream.tell() > MAX_APPLE_XML_BYTES:
        raise ActivityImportLimit("export too large")
    stream.seek(0)
    if zipfile.is_zipfile(stream):
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive, archive.open(_export_member(archive)) as member:
            return _parse_apple_xml(member)
    stream.seek(0)
    return _parse_apple_xml(stream)


def _hc_kind(value: object) -> ActivityKind | None:
    if not isinstance(value, str):
        return None
    value = value.rsplit(".", 1)[-1]
    key = "".join(c for c in value.lower() if c.isalnum())
    if key in ("exercisesession", "exercisesessions", "exercisesessionrecord", "exercisesessionrecords"):
        return "sport"
    if key in ("sleepsession", "sleepsessions", "sleepsessionrecord", "sleepsessionrecords"):
        return "sleep"
    return None


def _hc_records(payload: Any) -> Iterator[tuple[ActivityKind | None, Any]]:
    if isinstance(payload, list):
        for record in payload:
            yield _hc_kind(record.get("type") or record.get("recordType")) if isinstance(record, dict) else None, record
        return
    if not isinstance(payload, dict):
        raise ActivityImportError("expected a Health Connect records list or object")
    if "records" in payload and not isinstance(payload["records"], list):
        raise ActivityImportError("expected a Health Connect records list")
    for record in payload.get("records", []):
        yield _hc_kind(record.get("type") or record.get("recordType")) if isinstance(record, dict) else None, record
    lists_present = "records" in payload
    for name, records in payload.items():
        if name == "records" or not isinstance(records, list):
            continue
        lists_present = True
        kind = _hc_kind(name)
        for record in records:
            yield kind, record
    if not lists_present:
        raise ActivityImportError("expected a Health Connect records list")


def _hc_candidate(kind: ActivityKind, record: Any) -> ActivityCandidate:
    source = _SOURCES["health-connect"]
    default_title = "Training" if kind == "sport" else "Schlaf (Aufzeichnung)"
    if not isinstance(record, dict):
        return ActivityCandidate(kind, default_title, None, None, source, None, {}, "invalid_record")
    raw_metadata = record.get("metadata")
    metadata: dict[str, Any] = raw_metadata if isinstance(raw_metadata, dict) else {}
    origin = metadata.get("dataOrigin")
    if isinstance(origin, dict):
        origin = origin.get("packageName")
    origin = _text(origin, 200)
    record_id = _text(metadata.get("id") or record.get("id"), 200)
    details: dict[str, Any] = {"recordType": "ExerciseSession" if kind == "sport" else "SleepSession"}
    if origin is not None:
        details["dataOrigin"] = origin
    if record_id is not None:
        details["recordId"] = record_id
    activity_type = _type_value(record.get("exerciseType", record.get("activityType"))) if kind == "sport" else None
    if activity_type is not None:
        details["activityType"] = activity_type
    title = _text(record.get("title")) or (_exercise_title(activity_type) if kind == "sport" else default_title)
    # Without a record ID only an exact interval/source/type is deduplicated.
    identity = [kind, origin, record_id] if record_id else [kind, origin, activity_type]
    return _candidate(
        kind,
        title,
        record.get("startTime", record.get("startAt")),
        record.get("endTime", record.get("endAt")),
        source,
        details,
        identity,
        explicit_id=record_id is not None,
    )


def _parse_health_connect(stream: IO[bytes]) -> ActivityParseResult:
    stream.seek(0)
    content = stream.read(MAX_JSON_BYTES + 1)
    if len(content) > MAX_JSON_BYTES:
        raise ActivityImportLimit("export too large")
    payload = json.loads(content)
    result = ActivityParseResult([])
    for kind, record in _hc_records(payload):
        if kind is None:
            result.ignored_count += 1
        else:
            result.add(_hc_candidate(kind, record))
    return result


def parse_activity_import(stream: IO[bytes], format: JournalImportFormat) -> ActivityParseResult:
    """Parse one export locally; never log source text or names."""
    try:
        return _parse_apple(stream) if format == "apple-health" else _parse_health_connect(stream)
    except ActivityImportError:
        raise
    except (ParseError, DefusedXmlException, zipfile.BadZipFile, OSError, EOFError, RuntimeError, ValueError) as exc:
        raise ActivityImportError("invalid activity export") from exc
