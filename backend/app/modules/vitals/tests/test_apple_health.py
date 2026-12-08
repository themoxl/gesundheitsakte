"""Apple Health export.xml streaming import with a synthetic export (DTD, records, BP correlations)."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.vitals.apple_health import import_export, pick_export_member
from tests.helpers import create_person

HEADER = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!-- HealthKit Export Version: 14 (synthetic) -->
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT ExportDate EMPTY>
<!ATTLIST ExportDate value CDATA #REQUIRED>
<!ELEMENT Me EMPTY>
<!ELEMENT Record ((MetadataEntry|HeartRateVariabilityMetadataList)*)>
<!ATTLIST Record type CDATA #REQUIRED unit CDATA #IMPLIED value CDATA #IMPLIED sourceName CDATA #REQUIRED
  startDate CDATA #REQUIRED endDate CDATA #REQUIRED creationDate CDATA #IMPLIED>
<!ELEMENT Correlation ((MetadataEntry|Record)*)>
<!ATTLIST Correlation type CDATA #REQUIRED sourceName CDATA #REQUIRED startDate CDATA #REQUIRED endDate CDATA #REQUIRED>
<!ELEMENT MetadataEntry EMPTY>
<!ATTLIST MetadataEntry key CDATA #REQUIRED value CDATA #REQUIRED>
]>
<HealthData locale="de_DE">
 <ExportDate value="2026-12-01 10:00:00 +0100"/>
 <Me HKCharacteristicTypeIdentifierDateOfBirth=""/>
"""


def record(kind: str, value: str, unit: str, start: str, source: str = "Synth-Uhr") -> str:
    return (
        f' <Record type="HKQuantityTypeIdentifier{kind}" sourceName="{source}" unit="{unit}" value="{value}" '
        f'creationDate="{start}" startDate="{start}" endDate="{start}"/>\n'
    )


def bp_correlation(start: str, systolic: int, diastolic: int, source: str = "Synth-Manschette") -> str:
    return (
        f' <Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="{source}" '
        f'startDate="{start}" endDate="{start}">\n'
        f'  <MetadataEntry key="HKWasUserEntered" value="1"/>\n'
        + record("BloodPressureSystolic", str(systolic), "mmHg", start, source).replace(" <Record", "  <Record")
        + record("BloodPressureDiastolic", str(diastolic), "mmHg", start, source).replace(" <Record", "  <Record")
        + " </Correlation>\n"
    )


def synthetic_export() -> bytes:
    body = HEADER
    # Apple lists the BP components also as plain records - these must not create extra measurements
    body += record("BloodPressureSystolic", "122", "mmHg", "2026-11-20 08:00:00 +0100", "Synth-Manschette")
    body += record("BloodPressureDiastolic", "78", "mmHg", "2026-11-20 08:00:00 +0100", "Synth-Manschette")
    for minute in range(5):
        body += record("HeartRate", str(60 + minute), "count/min", f"2026-11-20 09:0{minute}:00 +0100")
    body += record("RestingHeartRate", "55", "count/min", "2026-11-20 00:00:00 +0100")
    body += record("BodyMass", "165.3", "lb", "2026-11-20 07:00:00 +0100", "Synth-Waage")
    body += record("BodyTemperature", "99.5", "degF", "2026-11-21 19:00:00 +0100", "Synth-Thermometer")
    body += record("OxygenSaturation", "0.96", "%", "2026-11-21 23:00:00 +0100")
    body += record("RespiratoryRate", "14.5", "count/min", "2026-11-21 23:00:00 +0100")
    body += record("Height", "181", "cm", "2026-01-01 12:00:00 +0100", "Synth-Telefon")
    body += record("BodyMassIndex", "22.9", "count", "2026-11-20 07:00:00 +0100", "Synth-Waage")
    body += record("StepCount", "1200", "count", "2026-11-20 10:00:00 +0100")
    body += record("HeartRate", "900", "count/min", "2026-11-20 10:00:00 +0100")  # typo guard
    body += bp_correlation("2026-11-20 08:00:00 +0100", 122, 78)
    body += bp_correlation("2026-11-21 08:10:00 +0100", 126, 81)
    # a pair without correlation (older exports) is paired by time
    body += record("BloodPressureSystolic", "131", "mmHg", "2026-11-22 21:00:00 +0100", "Synth-App")
    body += record("BloodPressureDiastolic", "85", "mmHg", "2026-11-22 21:00:00 +0100", "Synth-App")
    body += ' <Workout workoutActivityType="HKWorkoutActivityTypeWalking" duration="30"/>\n'
    body += "</HealthData>\n"
    return body.encode()


def zipped(xml: bytes, name: str = "apple_health_export/export.xml") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
        archive.writestr(name, xml)
    return buffer.getvalue()


def _upload(client: TestClient, person_id: str, data: bytes, filename: str = "export.zip", types: str | None = None):
    form = {"person_id": person_id} | ({"types": types} if types else {})
    return client.post(
        "/api/v1/vitals/import/apple-health", data=form, files={"file": (filename, data, "application/zip")}
    )


def test_streaming_import_job(app: FastAPI, admin_client: TestClient, run_jobs: Callable[[FastAPI], int]) -> None:
    client = admin_client
    person = create_person(client, "Jonas Beispiel")
    uploaded = _upload(client, person["id"], zipped(synthetic_export()))
    assert uploaded.status_code == 202, uploaded.text
    record = uploaded.json()
    assert record["status"] == "queued" and record["kind"] == "apple_health" and record["jobId"]
    assert run_jobs(app) == 1
    done = client.get(f"/api/v1/vitals/imports/{record['id']}").json()
    assert done["status"] == "done", done
    # 5 HR + resting + weight + temperature + SpO2 + respiratory + height + BMI = 12, BP: 3 panels x 2
    assert done["createdCount"] == 18 and done["rejectedCount"] == 1
    assert done["progress"]["bytes"] == done["progress"]["totalBytes"] > 0

    def items(vtype: str) -> list[dict]:
        return client.get("/api/v1/vitals/measurements", params={"person_id": person["id"], "type": vtype}).json()[
            "items"
        ]

    bp = items("bp")
    assert [(m["values"]["systolic"], m["values"]["diastolic"]) for m in bp] == [(131, 85), (126, 81), (122, 78)]
    assert bp[2]["at"] == "2026-11-20T07:00:00Z" and bp[2]["source"] == "integration:apple-health"
    assert bp[2]["device"] == "Synth-Manschette"
    assert len(items("pulse")) == 5 and items("resting_pulse")[0]["values"]["value"] == 55
    assert abs(items("weight")[0]["values"]["value"] - 74.98) < 0.01
    assert abs(items("temperature")[0]["values"]["value"] - 37.5) < 0.01
    assert items("spo2")[0]["values"]["value"] == 96
    assert items("height")[0]["values"]["value"] == 181 and items("bmi")[0]["values"]["value"] == 22.9
    assert items("respiratory_rate")[0]["values"]["value"] == 14.5

    # the same export again: nothing new
    second = _upload(client, person["id"], zipped(synthetic_export(), "apple_health_export/Export.xml")).json()
    run_jobs(app)
    again = client.get(f"/api/v1/vitals/imports/{second['id']}").json()
    assert again["status"] == "done" and again["createdCount"] == 0 and again["duplicateCount"] >= 18
    listed = client.get("/api/v1/vitals/imports", params={"person_id": person["id"]}).json()
    assert listed["total"] == 2


def test_type_selection_plain_xml_and_failures(
    app: FastAPI, admin_client: TestClient, run_jobs: Callable[[FastAPI], int]
) -> None:
    client = admin_client
    person = create_person(client, "Mara Beispiel")
    only_weight = _upload(client, person["id"], synthetic_export(), "export.xml", types="weight").json()
    run_jobs(app)
    result = client.get(f"/api/v1/vitals/imports/{only_weight['id']}").json()
    assert result["status"] == "done" and result["createdCount"] == 1 and result["fileFormat"] == "xml"

    assert _upload(client, person["id"], b"not an export").json()["detail"]["code"] == "not_apple_health_export"
    no_xml = io.BytesIO()
    with zipfile.ZipFile(no_xml, "w") as archive:
        archive.writestr("readme.txt", "x")
    assert _upload(client, person["id"], no_xml.getvalue()).status_code == 400
    assert _upload(client, person["id"], synthetic_export(), types="steps").json()["detail"]["code"] == "unknown_type"

    broken = _upload(client, person["id"], zipped(synthetic_export()[:-40])).json()
    run_jobs(app)
    failed = client.get(f"/api/v1/vitals/imports/{broken['id']}").json()
    assert failed["status"] == "failed" and "invalid export" in failed["error"]
    job = client.get(f"/api/v1/jobs/{broken['jobId']}").json()
    assert job["status"] == "failed"


def test_entities_are_refused(app: FastAPI, admin_client: TestClient) -> None:
    """defusedxml: entity declarations (billion laughs) are rejected, nothing is written."""
    person = create_person(admin_client, "Lina Beispiel")
    evil = b'<?xml version="1.0"?><!DOCTYPE HealthData [<!ENTITY a "aaaa">]><HealthData>&a;</HealthData>'
    with app.state.db.session() as session:
        try:
            import_export(session, person["id"], io.BytesIO(evil))
        except Exception as exc:  # defusedxml.EntitiesForbidden
            assert "Entit" in type(exc).__name__
        else:  # pragma: no cover
            raise AssertionError("entity declaration was accepted")


def test_pick_export_member_prefers_export_xml() -> None:
    infos = [
        zipfile.ZipInfo("apple_health_export/export_cda.xml"),
        zipfile.ZipInfo("apple_health_export/exportieren.xml"),
    ]
    assert pick_export_member(infos).filename.endswith("exportieren.xml")
