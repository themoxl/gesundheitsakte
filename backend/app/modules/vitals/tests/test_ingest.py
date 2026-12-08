"""Ingest adapters with synthetic payloads: token auth, person binding, dedupe (per source and across
sources), Home Assistant entity mapping."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.modules.vitals.tests.util import ingest_token, raw_client
from tests.helpers import create_person

HAE_PAYLOAD = {
    "data": {
        "metrics": [
            {
                "name": "blood_pressure",
                "units": "mmHg",
                "data": [
                    {"date": "2026-11-28 08:00:00 +0100", "systolic": 121, "diastolic": 79},
                    {"date": "2026-11-29 08:05:00 +0100", "systolic": 124, "diastolic": 81},
                ],
            },
            {
                "name": "heart_rate",
                "units": "count/min",
                "data": [{"date": "2026-11-28 08:00:00 +0100", "Min": 58, "Avg": 64, "Max": 77, "source": "Uhr"}],
            },
            {"name": "weight_body_mass", "units": "lb", "data": [{"date": "2026-11-28 07:00:00 +0100", "qty": 160}]},
            {
                "name": "blood_oxygen_saturation",
                "units": "%",
                "data": [{"date": "2026-11-28 23:00:00 +0100", "qty": 0.97}],
            },
            {"name": "body_temperature", "units": "degC", "data": [{"date": "2026-11-28 09:00:00 +0100", "qty": 37.2}]},
            {"name": "step_count", "units": "count", "data": [{"date": "2026-11-28 00:00:00 +0100", "qty": 9000}]},
        ]
    }
}


def _values(client: TestClient, person_id: str, vtype: str) -> list[dict]:
    return client.get("/api/v1/vitals/measurements", params={"person_id": person_id, "type": vtype}).json()["items"]


def test_health_auto_export_auth_and_dedupe(admin_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Jonas Beispiel")
    raw = raw_client(client)
    url = "/api/v1/ingest/health-auto-export"
    assert raw.post(url, json=HAE_PAYLOAD).status_code == 401
    wrong = ingest_token(client, "Export", scopes=["export"])
    assert raw.post(url, json=HAE_PAYLOAD, headers={"Authorization": f"Bearer {wrong}"}).status_code == 403
    unbound = ingest_token(client, "Unbound")
    no_person = raw.post(url, json=HAE_PAYLOAD, headers={"Authorization": f"Bearer {unbound}"})
    assert no_person.status_code == 400 and no_person.json()["detail"]["code"] == "person_required"

    headers = {"Authorization": f"Bearer {ingest_token(client, 'iPhone', person['id'])}"}
    first = raw.post(url, json=HAE_PAYLOAD, headers=headers)
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["accepted"] == 6 and result["rejected"] == 0 and result["duplicates"] == 0
    assert "ignored: metric step_count" in result["errors"]
    second = raw.post(url, json=HAE_PAYLOAD, headers=headers).json()
    assert second["accepted"] == 0 and second["duplicates"] == 6

    bp = _values(client, person["id"], "bp")
    assert len(bp) == 2 and bp[0]["values"]["systolic"] == 124 and bp[0]["source"] == "integration:iPhone"
    assert bp[0]["context"]["adapter"] == "health-auto-export" and bp[1]["at"] == "2026-11-28T07:00:00Z"
    pulse = _values(client, person["id"], "pulse")[0]
    assert pulse["values"]["value"] == 64 and pulse["context"]["min"] == 58 and pulse["device"] == "Uhr"
    weight = _values(client, person["id"], "weight")[0]
    assert abs(weight["values"]["value"] - 72.57) < 0.01 and weight["rawUnits"]["value"] == "[lb_av]"
    assert _values(client, person["id"], "spo2")[0]["values"]["value"] == 97
    assert _values(client, person["id"], "temperature")[0]["values"]["value"] == 37.2


def test_health_connect_records_and_keyed_form(admin_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Mara Beispiel")
    headers = {"Authorization": f"Bearer {ingest_token(client, 'Pixel')}"}
    payload = {
        "person_id": person["id"],
        "records": [
            {
                "type": "BloodPressure",
                "time": "2026-11-28T08:00:00+01:00",
                "systolic": {"inMillimetersOfMercury": 118},
                "diastolic": {"inMillimetersOfMercury": 76},
                "measurementLocation": 3,
                "metadata": {"id": "hc-1", "dataOrigin": "com.example.bp"},
            },
            {
                "type": "HeartRateRecord",
                "samples": [
                    {"time": "2026-11-28T08:01:00+01:00", "beatsPerMinute": 66},
                    {"time": "2026-11-28T08:02:00+01:00", "beatsPerMinute": 68},
                ],
                "metadata": {"id": "hc-2"},
            },
            {"type": "Weight", "time": "2026-11-28T07:00:00+01:00", "weight": {"inGrams": 64500}},
            {
                "type": "BodyTemperature",
                "time": "2026-11-28T09:00:00+01:00",
                "temperature": {"inCelsius": 37.9},
                "measurementLocation": 8,
            },
            {"type": "OxygenSaturation", "time": "2026-11-28T09:00:00+01:00", "percentage": {"value": 96}},
            {"type": "Height", "time": "2026-11-01T09:00:00+01:00", "height": {"inMeters": 1.68}},
            {"type": "Steps", "time": "2026-11-01T09:00:00+01:00", "count": 100},
            {"type": "Weight", "time": "2026-11-28T07:00:00+01:00", "weight": {"inKilograms": 6450}},
        ],
        "respiratory_rate": [{"time": "2026-11-28T22:00:00+01:00", "rate": 15}],
    }
    raw = raw_client(client)
    result = raw.post("/api/v1/ingest/health-connect", json=payload, headers=headers).json()
    assert result["accepted"] == 8 and result["rejected"] == 1, result
    assert any("implausible_value" in e for e in result["errors"]) and "ignored: record steps" in result["errors"]
    again = raw.post("/api/v1/ingest/health-connect", json=payload, headers=headers).json()
    assert again["accepted"] == 0 and again["duplicates"] == 8
    bp = _values(client, person["id"], "bp")[0]
    assert (
        bp["values"]["systolic"] == 118
        and bp["context"]["location"] == "left_upper_arm"
        and bp["device"] == "com.example.bp"
    )
    assert _values(client, person["id"], "weight")[0]["values"]["value"] == 64.5
    assert _values(client, person["id"], "temperature")[0]["context"]["site"] == "ear"
    assert _values(client, person["id"], "height")[0]["values"]["value"] == 168
    assert len(_values(client, person["id"], "pulse")) == 2
    assert _values(client, person["id"], "respiratory_rate")[0]["values"]["value"] == 15


def test_generic_adapter_and_cross_source_dedupe(admin_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Lina Beispiel")
    other = create_person(client, "Paul Beispiel")
    bound = {"Authorization": f"Bearer {ingest_token(client, 'Skript', person['id'])}"}
    raw = raw_client(client)
    items = [
        {"type": "bp", "time": "2026-11-28T08:00:00+01:00", "systolic": 110, "diastolic": 70, "pulse": 80, "id": "a1"},
        {"type": "Gewicht", "time": "2026-11-28T08:00:00+01:00", "value": 30.5, "unit": "kg", "note": "synthetisch"},
        {"type": "unknown", "time": "2026-11-28T08:00:00+01:00", "value": 1},
        {"type": "temperature", "value": 37},
    ]
    result = raw.post("/api/v1/ingest/generic", json=items, headers=bound).json()
    assert result["accepted"] == 2 and result["rejected"] == 2
    mismatch = raw.post("/api/v1/ingest/generic", json={"person_id": other["id"], "measurements": items}, headers=bound)
    assert mismatch.status_code == 403 and mismatch.json()["detail"]["code"] == "token_person_mismatch"

    # the same blood pressure from another integration (other source) is recognised as duplicate
    hae = {
        "data": {
            "metrics": [
                {
                    "name": "blood_pressure",
                    "data": [{"date": "2026-11-28 08:00:00 +0100", "systolic": 110, "diastolic": 70}],
                }
            ]
        }
    }
    other_token = {"Authorization": f"Bearer {ingest_token(client, 'iPhone', person['id'])}"}
    cross = raw.post("/api/v1/ingest/health-auto-export", json=hae, headers=other_token).json()
    assert cross["accepted"] == 0 and cross["duplicates"] == 1
    assert len(_values(client, person["id"], "bp")) == 1


def test_home_assistant_mapping_and_panels(admin_client: TestClient, member_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Jonas Beispiel")
    for entity, code in (
        ("sensor.omron_sys", "bp_systolic"),
        ("sensor.omron_dia", "bp_diastolic"),
        ("sensor.omron_pulse", "heart_rate"),
    ):
        created = client.post(
            "/api/v1/vitals/ha-mappings",
            json={"entityId": entity, "code": code, "personId": person["id"], "groupKey": "omron"},
        )
        assert created.status_code == 201, created.text
    assert (
        client.post(
            "/api/v1/vitals/ha-mappings", json={"entityId": "sensor.omron_sys", "code": "bp_systolic"}
        ).status_code
        == 409
    )
    assert (
        client.post("/api/v1/vitals/ha-mappings", json={"entityId": "sensor.x", "code": "blood_pressure"}).status_code
        == 400
    )
    assert member_client.get("/api/v1/vitals/ha-mappings").status_code == 403
    mappings = client.get("/api/v1/vitals/ha-mappings").json()
    assert len(mappings) == 3

    token = ingest_token(client, "Home Assistant")
    headers = {"Authorization": f"Bearer {token}"}
    raw = raw_client(client)
    stamp = "2026-11-30T07:31:02.123456+00:00"

    def state(entity: str, value: str, unit: str) -> dict:
        return {
            "entity_id": entity,
            "state": value,
            "last_changed": "2026-11-30T07:31:05+00:00",
            "attributes": {"unit_of_measurement": unit, "measured_at": stamp, "friendly_name": "Omron (synthetisch)"},
        }

    payload = {
        "states": [
            state("sensor.omron_sys", "127", "mmHg"),
            state("sensor.omron_dia", "83", "mmHg"),
            state("sensor.omron_pulse", "61", "bpm"),
        ]
    }
    result = raw.post("/api/v1/ingest/home-assistant", json=payload, headers=headers).json()
    assert result["accepted"] == 3, result
    again = raw.post(
        "/api/v1/ingest/home-assistant", json=state("sensor.omron_sys", "127", "mmHg"), headers=headers
    ).json()
    assert again["duplicates"] == 1 and again["accepted"] == 0
    bp = _values(client, person["id"], "bp")
    assert len(bp) == 1 and bp[0]["values"] == {"systolic": 127, "diastolic": 83, "pulse": 61}
    assert bp[0]["at"] == "2026-11-30T07:31:02Z" and bp[0]["device"] == "Omron (synthetisch)"

    unmapped = raw.post("/api/v1/ingest/home-assistant", json=state("sensor.unknown", "1", "x"), headers=headers).json()
    assert unmapped["rejected"] == 1 and "not mapped" in unmapped["errors"][0]
    unavailable = raw.post(
        "/api/v1/ingest/home-assistant", json=state("sensor.omron_sys", "unavailable", "mmHg"), headers=headers
    ).json()
    assert unavailable["rejected"] == 1 and "unavailable" in unavailable["errors"][0]
    explicit = raw.post(
        "/api/v1/ingest/home-assistant",
        json={
            "entity_id": "sensor.waage",
            "state": "81.2",
            "code": "weight",
            "person_id": person["id"],
            "last_changed": stamp,
        },
        headers=headers,
    ).json()
    assert explicit["accepted"] == 1
    panel = raw.post(
        "/api/v1/ingest/home-assistant",
        json={
            "entity_id": "script.bp",
            "values": {"bp_systolic": 119, "bp_diastolic": 77},
            "person_id": person["id"],
            "last_changed": "2026-12-01T07:00:00Z",
        },
        headers=headers,
    ).json()
    assert panel["accepted"] == 2
    assert len(_values(client, person["id"], "bp")) == 2

    other = create_person(client, "Mara Beispiel")
    bound = {"Authorization": f"Bearer {ingest_token(client, 'HA Mara', other['id'])}"}
    clash = raw.post("/api/v1/ingest/home-assistant", json=state("sensor.omron_sys", "130", "mmHg"), headers=bound)
    assert clash.status_code == 403 and clash.json()["detail"]["code"] == "token_person_mismatch"

    mapping_id = mappings[0]["id"]
    disabled = client.patch(f"/api/v1/vitals/ha-mappings/{mapping_id}", json={"enabled": False})
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    assert client.delete(f"/api/v1/vitals/ha-mappings/{mapping_id}").status_code == 204
    adapters = {a["name"] for a in client.get("/api/v1/ingest").json()}
    assert {"health-auto-export", "health-connect", "generic", "home-assistant"} <= adapters
