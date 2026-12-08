"""Immunizations module against the repo catalog: CRUD, access, overview, reminders, Thea, summary, timeline,
export, search, capture and demo data. Synthetic data only."""

from __future__ import annotations

import datetime
from collections.abc import Iterator
from datetime import date

import pytest
from dateutil.relativedelta import relativedelta
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from app.modules.immunizations.demo import seed_demo
from app.modules.immunizations.models import Immunization
from tests.helpers import ORIGIN, PASSWORD, create_person, login, make_pdf, upload

TODAY = date.today()


@pytest.fixture
def iapp(make_app) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def iclient(iapp: FastAPI) -> Iterator[TestClient]:
    with TestClient(iapp, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def _adult(client: TestClient, name: str = "Erika Beispiel") -> dict:
    return create_person(client, name, birthDate="1980-04-02")


def _add(client: TestClient, person_id: str, day: date, vaccine: str, **extra: object) -> dict:
    body = {"personId": person_id, "administeredOn": day.isoformat(), "vaccineName": vaccine, **extra}
    response = client.post("/api/v1/immunizations", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_crud_and_catalog_matching(iclient: TestClient) -> None:
    person = _adult(iclient)
    boostrix = _add(iclient, person["id"], TODAY - relativedelta(years=3), "Boostrix", batch=" AB 12 ", doseNumber=1)
    assert boostrix["productId"] == "tdap" and boostrix["targets"] == ["tetanus", "diphtheria", "pertussis"]
    assert boostrix["targetNames"][0] == "Tetanus" and boostrix["batch"] == "AB 12"
    manual = _add(iclient, person["id"], TODAY - relativedelta(years=1), "Hausmischung", targets=["influenza"])
    assert manual["productId"] is None and manual["targets"] == ["influenza"]
    empty = _add(iclient, person["id"], TODAY - relativedelta(months=1), "Td-pur", targets=[])
    assert empty["productId"] == "td" and empty["targets"] == []  # explicit empty choice is kept

    assert (
        iclient.post(
            "/api/v1/immunizations",
            json={"personId": person["id"], "administeredOn": "2020-01-01", "vaccineName": "x", "targets": ["nope"]},
        ).json()["detail"]["code"]
        == "unknown_target"
    )
    assert (
        iclient.post(
            "/api/v1/immunizations",
            json={"personId": person["id"], "administeredOn": "2020-01-01", "vaccineName": "x", "doseNumber": 0},
        ).status_code
        == 422
    )

    listed = iclient.get("/api/v1/immunizations", params={"person_id": person["id"]}).json()
    assert listed["total"] == 3 and listed["items"][0]["id"] == empty["id"]  # newest first
    by_target = iclient.get("/api/v1/immunizations", params={"person_id": person["id"], "target": "pertussis"}).json()
    assert [i["id"] for i in by_target["items"]] == [boostrix["id"]]
    assert iclient.get("/api/v1/immunizations", params={"person_id": person["id"], "q": "ab 1"}).json()["total"] == 1

    renamed = iclient.patch(f"/api/v1/immunizations/{manual['id']}", json={"vaccineName": "Twinrix"}).json()
    assert renamed["productId"] == "hepab" and renamed["targets"] == ["hepatitis_a", "hepatitis_b"]
    chosen = iclient.patch(f"/api/v1/immunizations/{manual['id']}", json={"targets": ["hepatitis_a"]}).json()
    assert chosen["targets"] == ["hepatitis_a"]
    assert iclient.patch(f"/api/v1/immunizations/{manual['id']}", json={"vaccineName": None}).status_code == 400

    catalog = iclient.get("/api/v1/immunizations/catalog").json()
    assert catalog["loaded"] and any(r["id"] == "td_booster" and not r["needsReview"] for r in catalog["rules"])
    assert any(p["id"] == "tdap" and "Boostrix" in p["aliases"] for p in catalog["products"])

    assert iclient.delete(f"/api/v1/immunizations/{manual['id']}").status_code == 204
    assert iclient.get(f"/api/v1/immunizations/{manual['id']}").status_code == 404


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    body = {"personId": person["id"], "administeredOn": "2020-01-01", "vaccineName": "Synthetisch"}
    created = admin_client.post("/api/v1/immunizations", json=body)
    assert created.status_code == 201, created.text  # empty test catalog: free values allowed
    entry = created.json()
    for path in ("/api/v1/immunizations", "/api/v1/immunizations/overview"):
        response = member_client.get(path, params={"person_id": person["id"]})
        assert response.status_code == 403 and response.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"/api/v1/immunizations/{entry['id']}").status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/immunizations", params={"person_id": person["id"]}).json()["total"] == 1
    overview = member_client.get("/api/v1/immunizations/overview", params={"person_id": person["id"]}).json()
    assert overview["catalogLoaded"] is False and overview["targets"][0]["targetId"] == "_unassigned"
    assert member_client.post("/api/v1/immunizations", json=body).status_code == 403
    assert member_client.delete(f"/api/v1/immunizations/{entry['id']}").status_code == 403


def test_overview_reminders_and_thea(iclient: TestClient) -> None:
    person = _adult(iclient)
    last_td = TODAY - relativedelta(years=11)
    old = _add(iclient, person["id"], last_td, "Td-pur")
    overview = iclient.get("/api/v1/immunizations/overview", params={"person_id": person["id"]}).json()
    assert overview["catalogLoaded"] and overview["birthDateKnown"] and overview["dueCount"] >= 1
    tetanus = next(t for t in overview["targets"] if t["targetId"] == "tetanus")
    td_rule = next(r for r in tetanus["rules"] if r["ruleId"] == "td_booster")
    assert td_rule["status"] == "due" and td_rule["dueOn"] == (last_td + relativedelta(years=10)).isoformat()
    assert td_rule["sourceUrl"].startswith("https://www.rki.de/") and td_rule["needsReview"] is False

    synced = iclient.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()
    assert synced["created"] >= 1  # other modules (checkups) may add their own reminders for the person
    reminders = iclient.get("/api/v1/reminders", params={"person_id": person["id"]}).json()["items"]
    assert len([r for r in reminders if r["sourceModule"] == "immunizations"]) == 1
    td_reminder = next(r for r in reminders if r["sourceModule"] == "immunizations")
    assert td_reminder["title"].startswith("Td-Auffrischung") and td_reminder["targetId"] == old["id"]
    assert iclient.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()["created"] == 0

    ctx = {"module": "immunizations", "screen": "overview", "personId": person["id"]}
    statements = iclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    due = next(s for s in statements if s["kind"] == "erinnerung")
    assert "Td-Auffrischung laut Katalog fällig seit" in due["text"]
    assert [s["kind"] for s in due["sources"]] == ["catalog_rule", "entry"]

    # a new booster replaces the reminder (new key) and the statement disappears
    new = _add(iclient, person["id"], TODAY - relativedelta(days=3), "Boostrix")
    iclient.post("/api/v1/reminders/sync", params={"person_id": person["id"]})
    reminders = iclient.get("/api/v1/reminders", params={"person_id": person["id"]}).json()["items"]
    open_td = [r for r in reminders if r["sourceModule"] == "immunizations" and r["status"] == "open"]
    assert len(open_td) == 1 and open_td[0]["targetId"] == new["id"]
    statements = iclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    assert not any("fällig seit" in s["text"] for s in statements)

    detail = {**ctx, "screen": "detail", "selection": {"type": "immunization", "id": new["id"]}}
    statements = iclient.post("/api/v1/thea/statements", json=detail).json()["statements"]
    assert statements[0]["kind"] == "fakt" and "Boostrix" in statements[0]["text"]
    assert any(s["kind"] == "hinweis" for s in statements) is False


def test_thea_hints_without_birth_date_and_unassigned(iclient: TestClient) -> None:
    person = create_person(iclient, "Ohne Datum")
    ctx = {"module": "immunizations", "screen": "overview", "personId": person["id"]}
    texts = [s["text"] for s in iclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert any("Geburtsdatum" in t for t in texts) and any("Noch keine Impfungen" in t for t in texts)
    row = _add(iclient, person["id"], TODAY - relativedelta(years=1), "Fantasieimpfstoff")
    assert row["targets"] == []
    statements = iclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    assert any(s["kind"] == "pruefhinweis" and s["sources"][0]["ref"]["id"] == row["id"] for s in statements)


def test_summary_timeline_export_search_links(iclient: TestClient, iapp: FastAPI) -> None:
    person = _adult(iclient)
    td = _add(iclient, person["id"], date(2019, 5, 6), "Boostrix", batch="SYN-42")
    _add(iclient, person["id"], date(2024, 10, 1), "Influsplit Tetra")
    emergency = iclient.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    tetanus = next(s for s in emergency["sections"] if s["key"] == "immunizations_tetanus")
    assert tetanus["items"][0]["value"] == "06.05.2019" and tetanus["items"][0]["sourceRef"]["id"] == td["id"]
    visit = iclient.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    status = next(s for s in visit["sections"] if s["key"] == "immunizations")
    assert {i["label"] for i in status["items"]} >= {"Tetanus", "Influenza (Grippe)"}

    timeline = iclient.get("/api/v1/timeline", params={"person_id": person["id"]}).json()["items"]
    event = next(e for e in timeline if e["id"] == f"immunizations:immunization:{td['id']}")
    assert event["at"].startswith("2019-05-06") and "Tetanus" in event["summary"]
    export = iclient.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert len(export["modules"]["immunizations"]["immunizations_immunization"]) == 2
    hits = iclient.get("/api/v1/search", params={"q": "SYN-42"}).json()["items"]
    assert any(h["id"] == td["id"] for h in hits)

    doc = upload(iclient, person["id"], make_pdf([["Impfpass"]]), kind="vaccination_record")["document"]
    linked = iclient.post(f"/api/v1/immunizations/{td['id']}/sources", json={"documentId": doc["id"]})
    assert linked.status_code == 201 and linked.json()["sources"][0]["id"] == doc["id"]
    unlinked = iclient.delete(f"/api/v1/immunizations/{td['id']}/sources/{doc['id']}")
    assert unlinked.json()["sources"] == []
    note = iclient.post("/api/v1/notes", json={"targetType": "immunization", "targetId": td["id"], "text": "x"})
    assert note.status_code == 201


def test_capture_impfbuch_page(iclient: TestClient, iapp: FastAPI, run_jobs) -> None:
    person = _adult(iclient)
    doc = upload(
        iclient, person["id"], make_pdf([["Impfungen", "12.03.2024 Boostrix Ch.-B. AC52B", "Dr. Synthetisch"]])
    )["document"]
    run_jobs(iapp)
    payload = {
        "entries": [
            {"administered_on": "12.03.2024", "vaccine_name": "Boostrix", "batch": "AC52B"},
            {"administered_on": "01.02.2025", "vaccine_name": "Unbekannt X", "targets_text": "Tetanus, Keuchhusten"},
            {"vaccine_name": "Ohne Datum", "include": False},
            {"administered_on": "01.01.2099", "vaccine_name": "Zukunft"},
        ]
    }
    response = iclient.post(
        "/api/v1/capture",
        json={
            "personId": person["id"],
            "kind": "immunizations.impfbuch_page",
            "payload": payload,
            "documentId": doc["id"],
        },
    )
    assert response.status_code == 201, response.text
    capture = response.json()
    entries = capture["payload"]["entries"]
    assert entries[0]["administered_on"] == "2024-03-12" and entries[0]["product_id"] == "tdap"
    assert entries[1]["product_id"] is None and entries[1]["targets"] == ["tetanus", "pertussis"]
    checks = {(c["item"], c["rule"]): c["status"] for c in capture["checks"]}
    assert checks[("/entries/0/vaccine_name", "mapped")] == "ok"
    assert checks[("/entries/0/batch", "verbatim")] == "ok"
    assert checks[("/entries/1/vaccine_name", "mapped")] == "warn"
    assert checks[("/entries/2/administered_on", "date_present")] == "fail"
    assert checks[("/entries/3/administered_on", "date_not_future")] == "fail"

    # drop the future entry in review, then apply
    payload_fixed = {"entries": [e for e in entries if e["vaccine_name"] != "Zukunft"]}
    assert iclient.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": payload_fixed}).status_code == 200
    applied = iclient.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied" and len(applied["appliedRefs"]) == 2
    rows = iclient.get("/api/v1/immunizations", params={"person_id": person["id"]}).json()["items"]
    assert {r["vaccineName"] for r in rows} == {"Boostrix", "Unbekannt X"}
    assert all(r["origin"] == "capture" and r["sources"][0]["id"] == doc["id"] for r in rows)

    # same page again: no duplicates; an included entry without date is refused
    again = iclient.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "immunizations.impfbuch_page", "payload": payload_fixed},
    ).json()
    iclient.post(f"/api/v1/capture/{again['id']}/apply")
    assert iclient.get("/api/v1/immunizations", params={"person_id": person["id"]}).json()["total"] == 2
    no_date = iclient.post(
        "/api/v1/capture",
        json={
            "personId": person["id"],
            "kind": "immunizations.impfbuch_page",
            "payload": {"entries": [{"vaccine_name": "Boostrix"}]},
        },
    ).json()
    refused = iclient.post(f"/api/v1/capture/{no_date['id']}/apply")
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "missing_date"


def test_seed_demo(iclient: TestClient, iapp: FastAPI) -> None:
    persons = {
        "mara": create_person(iclient, "Mara Demo", birthDate="1984-05-14")["id"],
        "lina": create_person(iclient, "Lina Demo", birthDate="2016-03-21")["id"],
    }
    with iapp.state.db.session() as session:
        seed_demo(session, persons, TODAY)
        session.commit()
        assert session.query(Immunization).count() > 10
    ctx = {"module": "immunizations", "screen": "overview", "personId": persons["mara"]}
    texts = [s["text"] for s in iclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert any("Td-Auffrischung laut Katalog fällig seit" in t for t in texts)
    lina = iclient.get("/api/v1/immunizations/overview", params={"person_id": persons["lina"]}).json()
    hpv = next(t for t in lina["targets"] if t["targetId"] == "hpv")
    assert hpv["rules"][0]["status"] == "open" and hpv["rules"][0]["needsReview"] is True


def test_seed_demo_without_catalog(admin_client: TestClient, app: FastAPI) -> None:
    persons = {"paul": create_person(admin_client, "Paul Demo", birthDate="2023-11-08")["id"]}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        rows = session.query(Immunization).all()
        assert rows and all(r.targets for r in rows)


def test_member_login_helper_is_synthetic(iclient: TestClient) -> None:
    # sanity check that the custom client works with a second account (person access via grants)
    iclient.post("/api/v1/auth/users", json={"username": "gast", "password": PASSWORD, "role": "member"})
    person = _adult(iclient, "Gast Person")
    iclient.post("/api/v1/auth/logout")
    login(iclient, "gast")
    assert iclient.get("/api/v1/immunizations/overview", params={"person_id": person["id"]}).status_code == 403
