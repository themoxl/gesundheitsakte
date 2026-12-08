"""Episodes: CRUD, person access, fever curve (core observations + links), Thea, timeline, export, search,
summary and demo seeding. Synthetic data only."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings
from app.modules.episodes.service import format_ago, format_duration
from tests.helpers import ORIGIN, PASSWORD, create_person

VITALS_CATALOG = REPO_ROOT / "catalog" / "observations" / "vitals.yaml"


@pytest.fixture(autouse=True)
def _vitals_catalog(settings: Settings) -> None:
    shutil.copy(VITALS_CATALOG, Path(settings.catalog_dir) / "observations" / "vitals.yaml")


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _setup_episode(client: TestClient, person_id: str, *, started: datetime) -> dict:
    response = client.post(
        "/api/v1/episodes",
        json={"personId": person_id, "title": "Fieber", "startedAt": iso(started), "notes": "Kita"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_episode_flow_and_contracts(admin_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Paul Beispiel")
    now = datetime.now(UTC)
    started = now - timedelta(days=2, hours=6, minutes=5)
    episode = _setup_episode(client, person["id"], started=started)
    assert episode["status"] == "open" and episode["stats"]["readingCount"] == 0
    eid = episode["id"]

    # temperature readings -> core observations linked to the episode
    for hours, value in ((2, 38.4), (8, 39.4), (20, 38.1)):
        body = {"value": value, "at": iso(started + timedelta(hours=hours)), "site": "ear"}
        created = client.post(f"/api/v1/episodes/{eid}/temperatures", json=body)
        assert created.status_code == 201, created.text
        assert created.json()["linked"] is True and created.json()["unit"] == "Cel"
    implausible = client.post(f"/api/v1/episodes/{eid}/temperatures", json={"value": 391, "at": iso(now)})
    assert implausible.status_code == 400 and implausible.json()["detail"]["code"] == "implausible_value"

    # a reading entered elsewhere (vitals) inside the window shows up, one outside does not
    inside = client.post(
        "/api/v1/observations",
        json={
            "personId": person["id"],
            "category": "vital-signs",
            "code": "body_temperature",
            "valueNum": 37.9,
            "effectiveAt": iso(started + timedelta(hours=30)),
        },
    ).json()
    client.post(
        "/api/v1/observations",
        json={
            "personId": person["id"],
            "category": "vital-signs",
            "code": "body_temperature",
            "valueNum": 36.8,
            "effectiveAt": iso(started - timedelta(days=3)),
        },
    )

    symptom = client.post(
        "/api/v1/episodes/symptoms",
        json={"personId": person["id"], "episodeId": eid, "at": iso(started), "symptom": "fever", "intensity": 2},
    )
    assert symptom.status_code == 201, symptom.text
    other = client.post(
        "/api/v1/episodes/symptoms",
        json={"personId": person["id"], "episodeId": eid, "at": iso(started), "symptom": "other"},
    )
    assert other.status_code == 422
    custom = client.post(
        "/api/v1/episodes/symptoms",
        json={
            "personId": person["id"],
            "episodeId": eid,
            "at": iso(started + timedelta(hours=5)),
            "symptom": "other",
            "label": "Quengelig",
            "intensity": 1,
        },
    ).json()
    assert custom["display"] == "Quengelig"

    dose = " ½ Zäpfchen  (Beispiel) "
    admin_at = now - timedelta(hours=4, minutes=10, seconds=20)
    first = client.post(
        "/api/v1/episodes/administrations",
        json={
            "personId": person["id"],
            "episodeId": eid,
            "at": iso(now - timedelta(hours=9)),
            "medicationLabel": "Fiebersaft",
            "doseText": "1 Messlöffel",
        },
    )
    assert first.status_code == 201, first.text
    last = client.post(
        "/api/v1/episodes/administrations",
        json={
            "personId": person["id"],
            "episodeId": eid,
            "at": iso(admin_at),
            "medicationLabel": "Zäpfchen",
            "doseText": dose,
        },
    ).json()
    assert last["doseText"] == dose  # stored exactly as entered

    detail = client.get(f"/api/v1/episodes/{eid}/detail").json()
    assert [r["value"] for r in detail["readings"]] == [38.4, 39.4, 38.1, 37.9]
    assert [r["linked"] for r in detail["readings"]] == [True, True, True, False]
    assert detail["maxReading"]["value"] == 39.4
    assert detail["lastAdministration"]["id"] == last["id"]
    assert detail["episode"]["stats"]["readingCount"] == 4
    assert detail["episode"]["stats"]["administrationCount"] == 2
    assert [s["display"] for s in detail["symptoms"]] == ["Fieber", "Quengelig"]
    assert detail["temperaturePlausibleMin"] == 30

    links = client.get("/api/v1/links", params={"type": "episode", "id": eid}).json()
    assert links["total"] == 3 and {link["relation"] for link in links["items"]} == {"episode_reading"}

    # only readings recorded in this episode can be deleted here
    refused = client.delete(f"/api/v1/episodes/{eid}/temperatures/{inside['id']}")
    assert refused.status_code == 409
    linked_id = detail["readings"][0]["id"]
    assert client.delete(f"/api/v1/episodes/{eid}/temperatures/{linked_id}").status_code == 204
    assert client.get(f"/api/v1/observations/{linked_id}").status_code == 404

    active = client.get("/api/v1/episodes/active", params={"person_id": person["id"]}).json()
    assert active["id"] == eid
    assert client.get("/api/v1/episodes", params={"person_id": person["id"], "status": "closed"}).json()["total"] == 0

    # Thea: facts with sources, fixed hint, never a next dose
    ctx = {
        "module": "episodes",
        "screen": "detail",
        "personId": person["id"],
        "entities": [{"type": "episode", "id": eid, "label": "Fieber"}],
    }
    statements = client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    texts = [s["text"] for s in statements]
    assert any("läuft seit 2 Tagen 6 Stunden, 3 Messungen" in text for text in texts), texts
    assert any(text.startswith("Höchster Wert 39,4 °C am") for text in texts), texts
    assert any(f"Letzte Gabe Zäpfchen {' '.join(dose.split())} vor 4 h 10 min" in text for text in texts), texts
    assert any("116 117" in text for text in texts)
    assert all("nächst" not in text.lower() and "next" not in text.lower() for text in texts)
    assert all(s["sources"] for s in statements if s["kind"] == "fakt")
    family = client.post("/api/v1/thea/statements", json={"module": "episodes", "screen": "list"}).json()
    assert family["statements"] == []

    # timeline: one event per episode + standalone administrations
    standalone = client.post(
        "/api/v1/episodes/administrations",
        json={"personId": person["id"], "at": iso(now - timedelta(days=20)), "medicationLabel": "Nasenspray"},
    ).json()
    assert standalone["episodeId"] is None
    timeline = client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    ids = {e["id"] for e in timeline["items"]}
    assert f"episodes:episode:{eid}" in ids and f"episodes:episode_administration:{standalone['id']}" in ids

    export = client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    tables = export["modules"]["episodes"]
    assert len(tables["episodes_episode"]) == 1
    assert len(tables["episodes_symptom"]) == 2
    assert len(tables["episodes_administration"]) == 3

    hits = client.get("/api/v1/search", params={"q": "Nasensp"}).json()["items"]
    assert any(h["type"] == "episode_administration" for h in hits)
    assert any(h["type"] == "episode" for h in client.get("/api/v1/search", params={"q": "Fieb"}).json()["items"])
    assert any(
        h["type"] == "episode_symptom" for h in client.get("/api/v1/search", params={"q": "Fieber"}).json()["items"]
    )

    summary = client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "episodes")
    assert section["items"][0]["value"] == "Fieber"
    assert any(i["labelKey"] == "episodes:summary.administrations" and i["value"] == "2" for i in section["items"])
    emergency = client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    assert all(s["key"] != "episodes" for s in emergency["sections"])

    note = client.post("/api/v1/notes", json={"targetType": "episode", "targetId": eid, "text": "Arzt anrufen"})
    assert note.status_code == 201 and note.json()["personId"] == person["id"]

    # close, re-open, delete
    closed = client.patch(f"/api/v1/episodes/{eid}", json={"endedAt": iso(now)}).json()
    assert closed["status"] == "closed"
    assert client.get("/api/v1/episodes/active", params={"person_id": person["id"]}).json() is None
    bad = client.patch(f"/api/v1/episodes/{eid}", json={"endedAt": iso(started - timedelta(days=1))})
    assert bad.status_code == 400
    statements = client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    assert any("Letzte Gabe Zäpfchen" in s["text"] and " am " in s["text"] for s in statements)
    assert client.patch(f"/api/v1/episodes/{eid}", json={"endedAt": None}).json()["status"] == "open"
    assert client.delete(f"/api/v1/episodes/{eid}").status_code == 204
    remaining = client.get("/api/v1/episodes/administrations", params={"person_id": person["id"]}).json()
    assert remaining["total"] == 3 and all(a["episodeId"] is None for a in remaining["items"])
    assert client.get("/api/v1/links", params={"type": "episode", "id": eid}).json()["total"] == 0


def test_symptom_and_administration_updates(admin_client: TestClient) -> None:
    client = admin_client
    person = create_person(client, "Lina Beispiel")
    other = create_person(client, "Mara Beispiel")
    episode = _setup_episode(client, person["id"], started=datetime.now(UTC) - timedelta(hours=3))
    mismatch = client.post(
        "/api/v1/episodes/administrations",
        json={
            "personId": other["id"],
            "episodeId": episode["id"],
            "at": iso(datetime.now(UTC)),
            "medicationLabel": "X",
        },
    )
    assert mismatch.status_code == 400 and mismatch.json()["detail"]["code"] == "episode_mismatch"
    unknown = client.post(
        "/api/v1/episodes/symptoms",
        json={"personId": person["id"], "at": iso(datetime.now(UTC)), "symptom": "nonsense"},
    )
    assert unknown.status_code == 422
    ref = client.post(
        "/api/v1/episodes/administrations",
        json={
            "personId": person["id"],
            "at": iso(datetime.now(UTC)),
            "medicationLabel": "Saft",
            "refType": "episode",
            "refId": "missing",
        },
    )
    assert ref.status_code == 400 and ref.json()["detail"]["code"] == "unknown_reference"

    symptom = client.post(
        "/api/v1/episodes/symptoms",
        json={"personId": person["id"], "episodeId": episode["id"], "at": iso(datetime.now(UTC)), "symptom": "cough"},
    ).json()
    updated = client.patch(f"/api/v1/episodes/symptoms/{symptom['id']}", json={"intensity": 3, "symptom": "rash"})
    assert updated.status_code == 200 and updated.json()["intensity"] == 3 and updated.json()["display"] == "Ausschlag"
    assert client.patch(f"/api/v1/episodes/symptoms/{symptom['id']}", json={"intensity": 4}).status_code == 422
    assert client.delete(f"/api/v1/episodes/symptoms/{symptom['id']}").status_code == 204

    item = client.post(
        "/api/v1/episodes/administrations",
        json={"personId": person["id"], "at": iso(datetime.now(UTC)), "medicationLabel": "Saft", "doseText": "5 ml"},
    ).json()
    patched = client.patch(f"/api/v1/episodes/administrations/{item['id']}", json={"doseText": "2,5 ml"}).json()
    assert patched["doseText"] == "2,5 ml"
    assert client.delete(f"/api/v1/episodes/administrations/{item['id']}").status_code == 204
    catalog = client.get("/api/v1/episodes/symptom-catalog").json()
    assert any(c["id"] == "fever" and c["names"]["de"] == "Fieber" for c in catalog)


def test_member_without_grant_is_blocked(
    admin_client: TestClient, member_client: TestClient, grant: Callable[[str, str], None]
) -> None:
    person = create_person(admin_client, "Dora Beispiel")
    episode = _setup_episode(admin_client, person["id"], started=datetime.now(UTC) - timedelta(hours=2))
    listed = member_client.get("/api/v1/episodes", params={"person_id": person["id"]})
    assert listed.status_code == 403 and listed.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"/api/v1/episodes/{episode['id']}/detail").status_code == 403
    body = {"personId": person["id"], "title": "X", "startedAt": iso(datetime.now(UTC))}
    assert member_client.post("/api/v1/episodes", json=body).status_code == 403
    grant(person["id"], "read")
    assert member_client.get(f"/api/v1/episodes/{episode['id']}/detail").status_code == 200
    reading = {"value": 38.0, "at": iso(datetime.now(UTC))}
    assert member_client.post(f"/api/v1/episodes/{episode['id']}/temperatures", json=reading).status_code == 403


def test_unknown_code_without_catalog(make_app, tmp_path: Path) -> None:
    empty = tmp_path / "empty-catalog"
    (empty / "observations").mkdir(parents=True)
    with TestClient(make_app(catalog_dir=empty), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        person = create_person(client, "Ben Beispiel")
        episode = _setup_episode(client, person["id"], started=datetime.now(UTC))
        response = client.post(
            f"/api/v1/episodes/{episode['id']}/temperatures", json={"value": 38.0, "at": iso(datetime.now(UTC))}
        )
        assert response.status_code == 400 and response.json()["detail"]["code"] == "unknown_code"


def test_duration_formatting() -> None:
    assert format_duration(timedelta(days=2, hours=6, minutes=5), "de", dative=True) == "2 Tagen 6 Stunden"
    assert format_duration(timedelta(days=1), "de", dative=True) == "1 Tag"
    assert format_duration(timedelta(days=3, hours=1), "de") == "3 Tage 1 Stunde"
    assert format_duration(timedelta(hours=5, minutes=1), "en") == "5 hours 1 minute"
    assert format_duration(timedelta(minutes=0), "de") == "0 Minuten"
    assert format_ago(timedelta(hours=4, minutes=10, seconds=59)) == "4 h 10 min"
    assert format_ago(timedelta(minutes=35)) == "35 min"
    assert format_ago(timedelta(seconds=20)) == "< 1 min"
    assert format_ago(timedelta(hours=2)) == "2 h"
    assert format_ago(timedelta(days=1, hours=2), "de") == "1 Tag 2 Stunden"


def test_seed_demo_on_fresh_db(admin_client: TestClient, app: FastAPI) -> None:
    from app.modules.episodes.demo import seed_demo

    paul = create_person(admin_client, "Paul Beispiel")
    lina = create_person(admin_client, "Lina Beispiel")
    with app.state.db.session() as session:
        seed_demo(session, {"paul": paul["id"], "lina": lina["id"]}, date.today())
        session.commit()
    active = admin_client.get("/api/v1/episodes/active", params={"person_id": paul["id"]}).json()
    assert active is not None and active["title"] == "Fieber"
    detail = admin_client.get(f"/api/v1/episodes/{active['id']}/detail").json()
    assert len(detail["readings"]) >= 5 and detail["symptoms"] and detail["administrations"]
    assert all(30 <= r["value"] <= 45 for r in detail["readings"])
    closed = admin_client.get("/api/v1/episodes", params={"person_id": lina["id"], "status": "closed"}).json()
    assert closed["total"] == 1
    ctx = {"module": "episodes", "screen": "list", "personId": paul["id"]}
    texts = [s["text"] for s in admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert texts and all("nächst" not in text.lower() for text in texts)
    with app.state.db.session() as session:
        seed_demo(session, {}, date.today())  # missing keys are skipped
