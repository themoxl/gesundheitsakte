"""Synthetic workout/sleep exports. No real health data or personal names."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime

import pytest
from fastapi import UploadFile
from sqlalchemy import select

from app.config import Settings
from app.core.auth.models import PersonAccess, User
from app.core.persons.models import Person
from app.db import Database
from app.errors import ApiError
from app.modules.journal import importer
from app.modules.journal.import_api import commit_activity, preview_activity
from app.modules.journal.models import JournalEvent
from app.plugins import Registry

WORKOUT = (
    '<Workout workoutActivityType="HKWorkoutActivityTypeCycling" duration="30" durationUnit="min" '
    'sourceName="Synthetic private device name" startDate="2026-03-10 08:00:00 +0100" '
    'endDate="2026-03-10 08:30:00 +0100"><MetadataEntry key="Unrelated" value="Do not retain"/></Workout>'
)
APPLE_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [<!ELEMENT HealthData ANY>]>
<HealthData locale="de_DE">
  <Me HKCharacteristicTypeIdentifierDateOfBirth="01.01.1900" />
  {WORKOUT}
  {WORKOUT}
  <Workout workoutActivityType="HKWorkoutActivityTypeWalking" startDate="2026-03-10 08:00:00" />
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisInBed"
    sourceName="Synthetic device" startDate="2026-03-10 22:00:00 +0100"
    endDate="2026-03-11 06:00:00 +0100"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepREM"
    startDate="2026-03-10 23:00:00 +0100" endDate="2026-03-10 23:30:00 +0100"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAwake"
    startDate="2026-03-11 01:00:00 +0100" endDate="2026-03-11 01:10:00 +0100"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="UnknownStage"
    startDate="2026-03-11 02:00:00 +0100" endDate="2026-03-11 02:15:00 +0100"/>
  <Record type="HKQuantityTypeIdentifierHeartRate" value="60"/>
</HealthData>
""".encode()


def zip_export(data: bytes, member: str = "apple_health_export/Export.xml") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
        archive.writestr(member, data)
    return buffer.getvalue()


def upload(data: bytes) -> UploadFile:
    return UploadFile(io.BytesIO(data), filename="synthetic-export")


@pytest.mark.parametrize("zipped", [False, True])
def test_apple_workouts_and_sleep_segments(zipped: bool) -> None:
    parsed = importer.parse_activity_import(io.BytesIO(zip_export(APPLE_XML) if zipped else APPLE_XML), "apple-health")
    assert len(parsed.candidates) == 7 and parsed.ignored_count == 1
    workout, duplicate, invalid, in_bed, rem, awake, unknown = parsed.candidates
    assert workout.kind == "sport" and workout.title == "Radfahren"
    assert workout.start_at == datetime(2026, 3, 10, 7, tzinfo=UTC)
    assert workout.end_at == datetime(2026, 3, 10, 7, 30, tzinfo=UTC)
    assert workout.source_ref == duplicate.source_ref and workout.source == "import:apple-health"
    assert workout.details == {
        "recordType": "Workout",
        "activityType": "HKWorkoutActivityTypeCycling",
        "duration": "30",
        "durationUnit": "min",
    }
    assert invalid.error == "invalid_time_range" and invalid.source_ref is None
    assert all(item.kind == "sleep" for item in (in_bed, rem, awake, unknown))
    assert in_bed.title == "Schlafprotokoll: im Bett" and awake.title == "Schlafprotokoll: wach"
    assert rem.details["reportedStage"] == "HKCategoryValueSleepAnalysisAsleepREM"
    assert unknown.details["reportedStage"] == "UnknownStage"
    assert unknown.title == "Schlafabschnitt (Angabe aus Export)"


def test_health_connect_records_and_verbatim_source_type() -> None:
    data = {
        "records": [
            {
                "type": "ExerciseSessionRecord",
                "title": "Synthetische Fahrt",
                "exerciseType": 123,
                "startTime": "2026-03-10T08:00:00+01:00",
                "endTime": "2026-03-10T08:30:00+01:00",
                "metadata": {"id": "synthetic-record-id", "dataOrigin": {"packageName": "test.synthetic"}},
            },
            {"type": "SleepSession", "startTime": "2026-03-10T22:00:00Z", "endTime": "2026-03-11T06:00:00Z"},
            {"type": "ExerciseSession", "startTime": "2026-03-10T08:00:00", "endTime": "2026-03-10T08:20:00"},
            {"type": "HeartRate", "samples": []},
        ],
        "sleep_sessions": [
            {"startTime": "2026-03-11T00:00:00Z", "endTime": "2026-03-11T00:00:00Z"},
            "not a record",
        ],
        "exercise_sessions": [
            {"exerciseType": 9999, "startTime": "2026-03-11T08:00:00Z", "endTime": "2026-03-11T08:10:00Z"},
        ],
    }
    parsed = importer.parse_activity_import(io.BytesIO(json.dumps(data).encode()), "health-connect")
    assert len(parsed.candidates) == 6 and parsed.ignored_count == 1
    workout, sleep, naive, zero, nonrecord, unknown = parsed.candidates
    assert workout.title == "Synthetische Fahrt"
    assert workout.details["activityType"] == 123 and workout.details["dataOrigin"] == "test.synthetic"
    assert workout.details["recordId"] == "synthetic-record-id"
    assert workout.start_at == datetime(2026, 3, 10, 7, tzinfo=UTC)
    assert sleep.title == "Schlaf (Aufzeichnung)" and sleep.kind == "sleep"
    assert naive.error == zero.error == "invalid_time_range"
    assert nonrecord.error == "invalid_record"
    assert unknown.title == "Training" and unknown.details["activityType"] == 9999
    data["records"][0]["title"] = "Synthetisch verbessert"
    data["records"][0]["startTime"] = "2026-03-10T08:01:00+01:00"
    changed = importer.parse_activity_import(io.BytesIO(json.dumps(data).encode()), "health-connect")
    assert changed.candidates[0].source_ref == workout.source_ref  # stable source ID


@pytest.mark.parametrize(
    "data",
    [
        b"<Invalid/>",
        b'<!DOCTYPE HealthData [<!ENTITY x "synthetic">]><HealthData>&x;</HealthData>',
        b"<HealthData><Workout>",
        zip_export(b"<HealthData/>", "sample.xml"),
    ],
)
def test_invalid_apple_exports(data: bytes) -> None:
    with pytest.raises(importer.ActivityImportError):
        importer.parse_activity_import(io.BytesIO(data), "apple-health")


def test_resource_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importer, "MAX_APPLE_XML_BYTES", 500)
    with pytest.raises(importer.ActivityImportLimit):
        importer.parse_activity_import(
            io.BytesIO(zip_export(b"<HealthData>" + b" " * 1000 + b"</HealthData>")), "apple-health"
        )
    monkeypatch.setattr(importer, "MAX_JSON_BYTES", 5)
    with pytest.raises(importer.ActivityImportLimit):
        importer.parse_activity_import(io.BytesIO(b'{"records":[]}'), "health-connect")


def test_preview_commit_access_and_idempotency(settings: Settings) -> None:
    db = Database.for_settings(settings, registry=Registry.discover())
    try:
        with db.session() as session:
            person = Person(display_name="Demo Person", slug="demo-activity")
            other = Person(display_name="Other Person", slug="other-activity")
            admin = User(username="demo", password_hash="not-a-login", role="admin")
            reader = User(username="reader", password_hash="not-a-login", role="member")
            session.add_all([person, other, admin, reader])
            session.flush()
            session.add(PersonAccess(user_id=reader.id, person_id=person.id, level="read"))
            session.commit()
            with pytest.raises(ApiError) as denied:
                preview_activity(reader, session, person.id, "apple-health", upload(APPLE_XML))
            assert denied.value.status_code == 403
            preview = preview_activity(admin, session, person.id, "apple-health", upload(APPLE_XML))
            assert (preview.total, preview.new_count, preview.duplicate_count, preview.invalid_count) == (7, 5, 1, 1)
            assert preview.items[0].status == "new" and preview.items[1].status == "duplicate"
            assert preview.items[2].status == "invalid" and preview.items[2].source_ref is None
            assert session.scalar(select(JournalEvent)) is None  # preview does not write
            first = commit_activity(admin, session, person.id, "apple-health", upload(APPLE_XML))
            assert (first.created_count, first.duplicate_count, first.invalid_count, first.ignored_count) == (
                5,
                1,
                1,
                1,
            )
            event = session.scalar(select(JournalEvent).where(JournalEvent.kind == "sport"))
            assert event is not None
            event.description = "Synthetic personal note added after import"
            session.commit()
            second = commit_activity(admin, session, person.id, "apple-health", upload(zip_export(APPLE_XML)))
            assert (second.created_count, second.duplicate_count, second.invalid_count) == (0, 6, 1)
            session.refresh(event)
            assert event.description == "Synthetic personal note added after import"
            other_import = commit_activity(admin, session, other.id, "apple-health", upload(APPLE_XML))
            assert other_import.created_count == 5
            assert len(list(session.scalars(select(JournalEvent).where(JournalEvent.person_id == person.id)))) == 5
            with pytest.raises(ApiError) as invalid:
                commit_activity(admin, session, person.id, "health-connect", upload(b"not JSON"))
            assert invalid.value.status_code == 400 and invalid.value.code == "invalid_journal_import"
    finally:
        db.dispose()
