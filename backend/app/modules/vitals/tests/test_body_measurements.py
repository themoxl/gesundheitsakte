"""Vital signs at their organ in the body view (synthetic values only)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.modules.vitals.tests.util import iso

URL = "/api/v1/body/measurements"


def _record(client: TestClient, person_id: str, vtype: str, at: datetime, **values: float) -> None:
    body = {"personId": person_id, "type": vtype, "at": iso(at), "values": values}
    response = client.post("/api/v1/vitals/measurements", json=body)
    assert response.status_code in (200, 201), response.text


def _groups(client: TestClient, person_id: str, **filters: str) -> dict[str, dict]:
    response = client.get(URL, params={"person_id": person_id, **filters})
    assert response.status_code == 200, response.text
    return {group["id"]: group for group in response.json()}


def test_blood_pressure_and_pulse_at_the_heart_breathing_at_the_lungs(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    now = datetime.now(UTC).replace(microsecond=0)
    _record(admin_client, pid, "bp", now - timedelta(days=2), systolic=136, diastolic=88, pulse=70)
    _record(admin_client, pid, "bp", now - timedelta(hours=1), systolic=128, diastolic=82, pulse=64)
    _record(admin_client, pid, "resting_pulse", now - timedelta(hours=3), value=61)
    _record(admin_client, pid, "spo2", now - timedelta(hours=2), value=97)
    _record(admin_client, pid, "weight", now - timedelta(hours=2), value=72)  # no place on the body

    heart = _groups(admin_client, pid, body_area="heart")
    assert list(heart) == ["vitals:cardiovascular"]
    group = heart["vitals:cardiovascular"]
    assert (group["module"], group["label"], group["url"]) == ("vitals", "Herz & Gefäße", "/vitals")
    items = {item["code"]: item for item in group["items"]}
    # the pulse recorded along with a reading is listed once, under its own type
    assert list(items) == ["bp_systolic", "bp_diastolic", "heart_rate", "heart_rate_resting"]
    systolic = items["bp_systolic"]
    assert (systolic["value"], systolic["unit"], systolic["url"]) == (128, "mmHg", "/vitals/bp")
    assert (systolic["out"], systolic["refLow"], systolic["refHigh"]) == (None, None, None)
    assert [point["value"] for point in systolic["series"]] == [136, 128]  # one mean per day
    assert (items["heart_rate"]["value"], items["heart_rate"]["url"]) == (64, "/vitals/pulse")
    assert items["heart_rate_resting"]["value"] == 61

    assert list(_groups(admin_client, pid, body_system="cardiovascular")) == ["vitals:cardiovascular"]
    assert list(_groups(admin_client, pid, body_area="chest")) == ["vitals:cardiovascular", "vitals:respiratory"]
    lungs = _groups(admin_client, pid, body_area="lungs")["vitals:respiratory"]
    assert [(item["code"], item["value"]) for item in lungs["items"]] == [("oxygen_saturation", 97)]
    assert _groups(admin_client, pid, body_area="knee") == {}

    overview = admin_client.get("/api/v1/body/overview", params={"person_id": pid}).json()
    areas = {area["id"]: area for region in overview["regions"] for area in region["areas"]}
    systems = {system["id"]: system for system in overview["systems"]}
    assert (areas["heart"]["measurements"], areas["lungs"]["measurements"], areas["chest"]["measurements"]) == (4, 1, 5)
    assert (systems["cardiovascular"]["measurements"], systems["respiratory"]["measurements"]) == (4, 1)
