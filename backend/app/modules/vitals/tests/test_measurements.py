"""Measurements API, person access, charts, Thea, timeline, export, search, summary, demo. Synthetic data."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.vitals.tests.util import iso
from tests.helpers import create_person

FORBIDDEN_WORDS = ("hypertonie", "bluthochdruck", "normal", "zu hoch", "gefährlich", "grad 1", "erhöht")


def _bp(client: TestClient, person_id: str, at: datetime, sys: float, dia: float, pulse: float | None = None, **extra):
    values: dict[str, float | None] = {"systolic": sys, "diastolic": dia}
    if pulse is not None:
        values["pulse"] = pulse
    return client.post(
        "/api/v1/vitals/measurements",
        json={"personId": person_id, "type": "bp", "at": iso(at), "values": values, **extra},
    )


def test_blood_pressure_crud_and_dedupe(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    at = datetime(2026, 11, 30, 7, 30, 12, 345000, tzinfo=UTC)
    created = _bp(client, pid, at, 128, 82, 64, note="nach dem Aufstehen")
    assert created.status_code == 201, created.text
    m = created.json()
    assert m["type"] == "bp" and m["values"] == {"systolic": 128, "diastolic": 82, "pulse": 64}
    assert m["at"].startswith("2026-11-30T07:30:12") and m["unit"] == "mm[Hg]"
    assert set(m["observationIds"]) == {"systolic", "diastolic", "pulse"} and m["note"] == "nach dem Aufstehen"
    assert m["source"] == "manual" and m["verified"] is True

    # same measurement again: idempotent (200, same id)
    again = _bp(client, pid, at, 128, 82, 64)
    assert again.status_code == 200 and again.json()["id"] == m["id"]

    # core observations carry the panel group and LOINC codes
    obs = client.get("/api/v1/observations", params={"person_id": pid}).json()["items"]
    assert {o["loinc"] for o in obs} == {"8480-6", "8462-4", "8867-4"}
    assert {o["groupId"] for o in obs} == {m["id"]}

    listed = client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "bp"}).json()
    assert listed["total"] == 1 and listed["items"][0]["values"]["pulse"] == 64
    pulse_list = client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "pulse"}).json()
    assert pulse_list["total"] == 1  # pulse of the BP panel shows on the pulse page too

    patched = client.patch(f"/api/v1/vitals/measurements/{m['id']}", json={"values": {"systolic": 131, "pulse": None}})
    assert patched.status_code == 200, patched.text
    assert patched.json()["values"] == {"systolic": 131, "diastolic": 82, "pulse": None}
    readd = client.patch(f"/api/v1/vitals/measurements/{m['id']}", json={"values": {"pulse": 70}, "note": "x"})
    assert readd.json()["values"]["pulse"] == 70 and readd.json()["note"] == "x"
    bad = client.patch(f"/api/v1/vitals/measurements/{m['id']}", json={"values": {"systolic": None}})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "missing_component"

    assert client.delete(f"/api/v1/vitals/measurements/{m['id']}").status_code == 204
    assert client.get(f"/api/v1/vitals/measurements/{m['id']}").status_code == 404
    assert client.get("/api/v1/observations", params={"person_id": pid}).json()["total"] == 0


def test_validation_typo_guard_and_units(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    at = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
    typo = _bp(client, pid, at, 1280, 82)
    assert typo.status_code == 400
    assert typo.json()["detail"]["code"] == "implausible_value" and typo.json()["detail"]["component"] == "systolic"
    missing = client.post(
        "/api/v1/vitals/measurements",
        json={"personId": pid, "type": "bp", "at": iso(at), "values": {"systolic": 120}},
    )
    assert missing.json()["detail"]["code"] == "missing_component"
    unknown = client.post(
        "/api/v1/vitals/measurements", json={"personId": pid, "type": "mood", "at": iso(at), "values": {"value": 1}}
    )
    assert unknown.json()["detail"]["code"] == "unknown_type"
    weight = client.post(
        "/api/v1/vitals/measurements",
        json={"personId": pid, "type": "weight", "at": iso(at), "values": {"value": 154}, "unit": "lb"},
    )
    assert weight.status_code == 201, weight.text
    body = weight.json()
    assert abs(body["values"]["value"] - 69.85) < 0.01 and body["rawValues"]["value"] == 154
    assert body["rawUnits"]["value"] == "[lb_av]" and body["unit"] == "kg"
    fever = client.post(
        "/api/v1/vitals/measurements",
        json={
            "personId": pid,
            "type": "temperature",
            "at": iso(at),
            "values": {"value": 38.4},
            "context": {"site": "ear"},
        },
    )
    assert fever.status_code == 201 and fever.json()["context"] == {"site": "ear"}


def test_member_without_grant_is_blocked(
    admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable[[str, str], None]
) -> None:
    pid = person["id"]
    at = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
    m = _bp(admin_client, pid, at, 120, 80).json()
    for response in (
        member_client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "bp"}),
        member_client.get("/api/v1/vitals/overview", params={"person_id": pid}),
        member_client.get("/api/v1/vitals/series", params={"person_id": pid, "type": "bp"}),
        member_client.get(f"/api/v1/vitals/measurements/{m['id']}"),
        _bp(member_client, pid, at + timedelta(hours=1), 121, 81),
    ):
        assert response.status_code == 403, response.text
        assert response.json()["detail"]["code"] == "person_access_denied"
    grant(pid, "read")
    assert member_client.get(f"/api/v1/vitals/measurements/{m['id']}").status_code == 200
    assert _bp(member_client, pid, at + timedelta(hours=1), 121, 81).status_code == 403
    assert member_client.get("/api/v1/vitals/ha-mappings").status_code == 403


def test_series_overview_and_buckets(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    start = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)  # Monday
    for day in range(10):
        _bp(client, pid, start + timedelta(days=day), 120 + day, 80, 60 + day)
        _bp(client, pid, start + timedelta(days=day, hours=12), 130 + day, 84, 70)
    client.post(
        "/api/v1/vitals/measurements",
        json={"personId": pid, "type": "pulse", "at": iso(start), "values": {"value": 99}},
    )
    raw = client.get("/api/v1/vitals/series", params={"person_id": pid, "type": "bp"}).json()
    keys = {c["key"]: c for c in raw["components"]}
    assert len(keys["systolic"]["points"]) == 20 and len(keys["pulse"]["points"]) == 20  # standalone pulse excluded
    assert keys["systolic"]["points"][0]["id"] and raw["bucket"] == "raw" and raw["truncated"] is False

    daily = client.get("/api/v1/vitals/series", params={"person_id": pid, "type": "bp", "bucket": "day"}).json()
    systolic = next(c for c in daily["components"] if c["key"] == "systolic")["points"]
    assert len(systolic) == 10 and systolic[0]["v"] == 125 and systolic[0]["n"] == 2
    assert systolic[0]["min"] == 120 and systolic[0]["max"] == 130
    weekly = client.get("/api/v1/vitals/series", params={"person_id": pid, "type": "bp", "bucket": "week"}).json()
    assert [p["n"] for p in weekly["components"][0]["points"]] == [14, 6]
    monthly = client.get("/api/v1/vitals/series", params={"person_id": pid, "type": "pulse", "bucket": "month"}).json()
    assert monthly["components"][0]["points"][0]["n"] == 21

    ranged = client.get(
        "/api/v1/vitals/series",
        params={"person_id": pid, "type": "bp", "date_from": "2026-11-05", "date_to": "2026-11-06"},
    ).json()
    assert len(ranged["components"][0]["points"]) == 4

    overview = {o["type"]: o for o in client.get("/api/v1/vitals/overview", params={"person_id": pid}).json()}
    assert overview["bp"]["count"] == 20 and overview["bp"]["latest"]["values"]["systolic"] == 139
    assert overview["pulse"]["count"] == 21 and overview["weight"]["latest"] is None

    types = {t["slug"]: t for t in client.get("/api/v1/vitals/types").json()}
    assert types["bp"]["available"] is True and types["bp"]["components"][0]["plausibleMax"] == 300
    assert types["spo2"]["code"] == "oxygen_saturation"


def test_thea_timeline_export_search_summary(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    now = datetime.now(UTC).replace(microsecond=0)
    for index in range(4):
        _bp(
            client,
            pid,
            now - timedelta(days=3 + index),
            126 + index,
            80 + index,
            62,
            note="Notiz Synthetik" if index == 0 else None,
        )
    client.post(
        "/api/v1/vitals/measurements",
        json={"personId": pid, "type": "weight", "at": iso(now - timedelta(days=1)), "values": {"value": 72.4}},
    )
    ctx = {
        "module": "vitals",
        "screen": "trend",
        "personId": pid,
        "entities": [{"type": "observation_code", "id": "bp_systolic"}],
    }
    statements = client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    texts = [s["text"] for s in statements]
    assert any("letzte Messung 126/80 mmHg" in text and "vor 3 Tagen" in text for text in texts), texts
    assert any("Mittel der letzten 7 Tage: 128/82 mmHg aus 4 Messungen" in text for text in texts), texts
    assert all(s["sources"] for s in statements)
    assert not any(word in text.lower() for text in texts for word in FORBIDDEN_WORDS)

    overview_ctx = {"module": "vitals", "screen": "overview", "personId": pid}
    overview_statements = client.post("/api/v1/thea/statements", json=overview_ctx).json()["statements"]
    assert any("Körpergewicht" in s["text"] and "72,4 kg" in s["text"] for s in overview_statements)
    family = client.post("/api/v1/thea/statements", json={"module": "vitals", "screen": "overview"}).json()
    assert family["statements"] == []

    timeline = client.get("/api/v1/timeline", params={"person_id": pid, "modules": "vitals"}).json()["items"]
    vitals_events = [e for e in timeline if e["module"] == "vitals"]
    assert vitals_events and sum(int(e["title"].split()[1]) for e in vitals_events) == 5
    assert all(e["id"].startswith("vitals:vitals_week:") for e in vitals_events)

    export = client.get("/api/v1/export", params={"person_id": pid}).json()["modules"]["vitals"]
    rows = export["vitals_measurement"]
    assert len(rows) == 5
    bp_row = next(r for r in rows if r["type"] == "bp" and r["note"])
    assert bp_row["systolic"] == 126 and bp_row["diastolic"] == 80 and bp_row["pulse"] == 62

    hits = client.get("/api/v1/search", params={"q": "Blutdruck"}).json()["items"]
    assert any(h["module"] == "vitals" and h["url"] == "/vitals/bp" for h in hits)
    note_hits = client.get("/api/v1/search", params={"q": "Synthetik"}).json()["items"]
    assert any(h["type"] == "vital_measurement" for h in note_hits)

    summary = client.get(f"/api/v1/summary/{pid}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "vitals")
    labels = {i["label"]: i for i in section["items"]}
    assert (
        labels["Blutdruck"]["value"].startswith("126/80 mmHg")
        and "Mittel 30 Tage 128/82 mmHg" in labels["Blutdruck"]["detail"]
    )
    assert labels["Körpergewicht"]["value"] == "72,4 kg"
    emergency = client.get(f"/api/v1/summary/{pid}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "vitals" for s in emergency["sections"])

    # notes attach to measurements through the entity type
    measurement_id = bp_row["id"]
    note = client.post(
        "/api/v1/notes", json={"targetType": "vital_measurement", "targetId": measurement_id, "text": "x"}
    )
    assert note.status_code == 201 and note.json()["personId"] == pid


def test_seed_demo_on_fresh_db(app: FastAPI, admin_client: TestClient) -> None:
    from app.modules.vitals.demo import seed_demo

    persons = {
        key: create_person(admin_client, name)["id"]
        for key, name in (("jonas", "Jonas"), ("mara", "Mara"), ("lina", "Lina"))
    }
    today = date(2026, 12, 3)
    with app.state.db.session() as session:
        seed_demo(session, persons, today)
        session.commit()
        seed_demo(session, {"paul": "missing-is-fine"} | {}, today)  # unknown keys are skipped
        session.commit()
    bp = admin_client.get(
        "/api/v1/vitals/measurements", params={"person_id": persons["jonas"], "type": "bp", "limit": 1}
    ).json()
    assert bp["total"] > 150
    weight = admin_client.get(
        "/api/v1/vitals/measurements", params={"person_id": persons["mara"], "type": "weight"}
    ).json()
    assert weight["total"] == 27
    imports = admin_client.get("/api/v1/vitals/imports", params={"person_id": persons["jonas"]}).json()
    assert imports["total"] == 1 and imports["items"][0]["createdCount"] > 100
    # calling it again creates nothing new (dedupe)
    with app.state.db.session() as session:
        seed_demo(session, {"mara": persons["mara"]}, today)
        session.commit()
    again = admin_client.get(
        "/api/v1/vitals/measurements", params={"person_id": persons["mara"], "type": "weight"}
    ).json()
    assert again["total"] == 27
