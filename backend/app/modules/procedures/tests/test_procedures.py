"""Procedures module: CRUD, access, report/imaging links, contracts, capture, demo. Synthetic data only."""

from __future__ import annotations

import datetime
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.documents.models import Document
from app.entities import EntityType
from app.modules.procedures.demo import seed_demo
from app.modules.procedures.models import Procedure
from app.plugins import Plugin, Registry
from tests.helpers import ORIGIN, PASSWORD, create_person, make_pdf, upload

IMAGING_REGISTERED = "imaging_study" in Registry.discover().entity_types


def _create(client: TestClient, person_id: str, **extra: object) -> dict:
    body = {
        "personId": person_id,
        "kind": "mri",
        "title": "MRT Synthetik",
        "performedOn": datetime.date.today().isoformat(),
        **extra,
    }
    response = client.post("/api/v1/procedures", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_crud_validation_and_filters(admin_client: TestClient, person: dict) -> None:
    created = _create(
        admin_client,
        person["id"],
        title="  MRT   Schädel ",
        bodyRegion="Kopf",
        findingsSummary="Zeile eins.\nZeile zwei.",
        performedOn="2026-03-12",
    )
    assert created["title"] == "MRT Schädel" and created["performedOn"] == "2026-03-12"
    assert created["findingsSummary"] == "Zeile eins.\nZeile zwei."  # verbatim incl. line breaks
    assert created["reports"] == [] and created["imagingStudies"] == []

    missing_date = {"personId": person["id"], "title": "x"}
    assert admin_client.post("/api/v1/procedures", json=missing_date).status_code == 422
    bad_kind = {"personId": person["id"], "title": "x", "kind": "pet", "performedOn": "2026-01-01"}
    assert admin_client.post("/api/v1/procedures", json=bad_kind).status_code == 422

    xray = _create(admin_client, person["id"], kind="xray", title="Röntgen Synthetik", performedOn="2025-01-01")
    listed = admin_client.get("/api/v1/procedures", params={"person_id": person["id"]}).json()
    assert [p["id"] for p in listed["items"]] == [created["id"], xray["id"]]  # newest first
    only_xray = admin_client.get("/api/v1/procedures", params={"person_id": person["id"], "kind": "xray"}).json()
    assert [p["id"] for p in only_xray["items"]] == [xray["id"]]
    by_text = admin_client.get("/api/v1/procedures", params={"person_id": person["id"], "q": "zeile zwei"}).json()
    assert by_text["total"] == 1

    patched = admin_client.patch(f"/api/v1/procedures/{created['id']}", json={"kind": "ct", "bodyRegion": None})
    assert patched.status_code == 200, patched.text
    assert patched.json()["kind"] == "ct" and patched.json()["bodyRegion"] is None
    assert admin_client.patch(f"/api/v1/procedures/{created['id']}", json={"performedOn": None}).status_code == 400
    assert admin_client.patch(f"/api/v1/procedures/{created['id']}", json={"providerId": "y" * 32}).status_code == 400

    assert admin_client.delete(f"/api/v1/procedures/{created['id']}").status_code == 204
    assert admin_client.get(f"/api/v1/procedures/{created['id']}").status_code == 404


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    procedure = _create(admin_client, person["id"])
    response = member_client.get("/api/v1/procedures", params={"person_id": person["id"]})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"/api/v1/procedures/{procedure['id']}").status_code == 403
    assert (
        member_client.get("/api/v1/procedures/imaging-studies", params={"person_id": person["id"]}).status_code == 403
    )
    grant(person["id"], "read")
    assert member_client.get("/api/v1/procedures", params={"person_id": person["id"]}).json()["total"] == 1
    assert member_client.get(f"/api/v1/procedures/{procedure['id']}").status_code == 200
    body = {"personId": person["id"], "title": "x", "performedOn": "2026-01-01"}
    assert member_client.post("/api/v1/procedures", json=body).status_code == 403
    assert member_client.patch(f"/api/v1/procedures/{procedure['id']}", json={"note": "x"}).status_code == 403


def test_report_documents_via_core_links(admin_client: TestClient, person: dict) -> None:
    other = create_person(admin_client, "Otto Beispiel")
    doc = upload(admin_client, person["id"], make_pdf([["Befund"]]), kind="imaging_report")["document"]
    foreign = upload(admin_client, other["id"], make_pdf([["Fremd"]]), filename="f.pdf", kind="imaging_report")
    procedure = _create(admin_client, person["id"], reportDocumentId=doc["id"])
    assert [r["id"] for r in procedure["reports"]] == [doc["id"]]
    links = admin_client.get("/api/v1/links", params={"type": "procedure", "id": procedure["id"]}).json()
    assert links["items"][0]["relation"] == "report" and links["items"][0]["toId"] == doc["id"]

    bad = admin_client.post(
        f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": foreign["document"]["id"]}
    )
    assert bad.status_code == 400
    removed = admin_client.delete(f"/api/v1/procedures/{procedure['id']}/reports/{doc['id']}")
    assert removed.status_code == 200 and removed.json()["reports"] == []
    assert admin_client.delete(f"/api/v1/procedures/{procedure['id']}/reports/{doc['id']}").status_code == 404
    again = admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": doc["id"]})
    assert again.status_code == 201 and len(again.json()["reports"]) == 1
    admin_client.delete(f"/api/v1/procedures/{procedure['id']}")
    assert admin_client.get("/api/v1/links", params={"type": "procedure", "id": procedure["id"]}).json()["total"] == 0


@pytest.mark.skipif(IMAGING_REGISTERED, reason="an imaging module registers imaging_study")
def test_imaging_absent(admin_client: TestClient, person: dict) -> None:
    options = admin_client.get("/api/v1/procedures/imaging-studies", params={"person_id": person["id"]}).json()
    assert options == {"available": False, "items": []}
    procedure = _create(admin_client, person["id"])
    response = admin_client.post(f"/api/v1/procedures/{procedure['id']}/imaging-studies", json={"studyId": "s1"})
    assert response.status_code == 400 and response.json()["detail"]["code"] == "imaging_unavailable"


@pytest.fixture
def imaging_client(make_app) -> Iterator[tuple[TestClient, FastAPI]]:
    """App with a stand-in ``imaging_study`` entity type (backed by documents) - only the contract matters."""
    if IMAGING_REGISTERED:
        pytest.skip("real imaging module registered")
    fake = Plugin(
        name="fake_imaging",
        entity_types=[
            EntityType(
                name="imaging_study",
                model=Document,
                label=lambda d: d.title or "Studie",
                url="/imaging/studies/{id}",
            )
        ],
    )
    app = make_app(extra_plugins=[fake])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client, app


def test_imaging_links_via_entity_contract(imaging_client: tuple[TestClient, FastAPI]) -> None:
    client, _app = imaging_client
    person = create_person(client, "Ina Beispiel")
    other = create_person(client, "Ole Beispiel")
    study = upload(client, person["id"], make_pdf([["Serie"]]), title="Synthetische Studie")["document"]
    foreign = upload(client, other["id"], make_pdf([["Fremd"]]), filename="f.pdf", title="Fremd")["document"]

    options = client.get("/api/v1/procedures/imaging-studies", params={"person_id": person["id"]}).json()
    assert options["available"] is True
    assert [(i["id"], i["label"], i["url"]) for i in options["items"]] == [
        (study["id"], "Synthetische Studie", f"/imaging/studies/{study['id']}")
    ]

    procedure = _create(client, person["id"])
    bad = client.post(f"/api/v1/procedures/{procedure['id']}/imaging-studies", json={"studyId": foreign["id"]})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_imaging_study"
    missing = client.post(f"/api/v1/procedures/{procedure['id']}/imaging-studies", json={"studyId": "0" * 32})
    assert missing.status_code == 400

    linked = client.post(f"/api/v1/procedures/{procedure['id']}/imaging-studies", json={"studyId": study["id"]})
    assert linked.status_code == 201, linked.text
    assert linked.json()["imagingStudies"] == [
        {"id": study["id"], "label": "Synthetische Studie", "url": f"/imaging/studies/{study['id']}", "available": True}
    ]
    ctx = {
        "module": "procedures",
        "screen": "detail",
        "personId": person["id"],
        "selection": {"type": "procedure", "id": procedure["id"]},
    }
    statements = client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    imaging = next(s for s in statements if "Bildgebungsstudien" in s["text"])
    assert imaging["sources"][0]["ref"] == {"type": "imaging_study", "id": study["id"], "label": "Synthetische Studie"}

    # the study disappears -> link stays visible but unavailable
    client.delete(f"/api/v1/documents/{study['id']}")
    gone = client.get(f"/api/v1/procedures/{procedure['id']}").json()["imagingStudies"]
    assert gone == [{"id": study["id"], "label": study["id"], "url": None, "available": False}]
    removed = client.delete(f"/api/v1/procedures/{procedure['id']}/imaging-studies/{study['id']}")
    assert removed.status_code == 200 and removed.json()["imagingStudies"] == []


def test_contracts(admin_client: TestClient, person: dict) -> None:
    today = datetime.date.today()
    recent = _create(
        admin_client,
        person["id"],
        title="Ultraschall Synthetik",
        kind="ultrasound",
        bodyRegion="Bauch",
        performedOn=(today - datetime.timedelta(days=30)).isoformat(),
        findingsSummary="Unauffällig synthetisch.",
        providerText="Synthetische Praxis",
    )
    no_summary = _create(admin_client, person["id"], title="CT Synthetik", kind="ct", performedOn="2025-06-01")
    old = _create(admin_client, person["id"], title="Alt Synthetik", kind="xray", performedOn="2010-01-01")

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    event = next(e for e in timeline["items"] if e["id"] == f"procedures:procedure:{no_summary['id']}")
    assert event["at"].startswith("2025-06-01") and event["kind"] == "procedure" and event["icon"] == "scan"

    ctx = {"module": "procedures", "screen": "list", "personId": person["id"]}
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    counts = next(s for s in statements if "3 Untersuchungen" in s["text"])
    assert "Ultraschall Synthetik" in counts["text"] and counts["sources"][0]["ref"]["id"] == recent["id"]
    without = [s for s in statements if "ohne Zusammenfassung" in s["text"]]
    assert {s["sources"][0]["ref"]["id"] for s in without} == {no_summary["id"], old["id"]}
    assert any("01.06.2025" in s["text"] for s in without)

    note = admin_client.post("/api/v1/notes", json={"targetType": "procedure", "targetId": recent["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == person["id"]
    admin_client.post("/api/v1/notes", json={"targetType": "procedure", "targetId": recent["id"], "text": "y"})
    detail_ctx = {**ctx, "screen": "detail", "selection": {"type": "procedure", "id": recent["id"]}}
    detail = admin_client.post("/api/v1/thea/statements", json=detail_ctx).json()["statements"]
    assert any(s["kind"] == "fakt" and "2 Notizen" in s["text"] for s in detail)
    assert any(s["kind"] == "hinweis" and "kein Befundbericht" in s["text"] for s in detail)
    assert not any("ohne Zusammenfassung" in s["text"] for s in detail)

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert len(export["modules"]["procedures"]["procedures_procedure"]) == 3

    emergency = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "procedures_recent" for s in emergency["sections"])
    visit = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in visit["sections"] if s["key"] == "procedures_recent")
    assert [i["label"] for i in section["items"]] == ["Ultraschall Synthetik", "CT Synthetik"][: len(section["items"])]
    assert section["items"][0]["detail"] == "Bauch · Synthetische Praxis"
    assert all(i["label"] != "Alt Synthetik" for i in section["items"])

    hits = admin_client.get("/api/v1/search", params={"q": "unauffällig synth"}).json()["items"]
    assert any(h["type"] == "procedure" and h["id"] == recent["id"] for h in hits)


def test_capture_befund(admin_client: TestClient, app: FastAPI, person: dict, run_jobs) -> None:
    lines = [
        "Synthetische Radiologie",
        "MRT Schädel nativ vom 12.03.2026",
        "Beurteilung:",
        "Kein Nachweis einer synthetischen Auffälligkeit.",
    ]
    doc = upload(admin_client, person["id"], make_pdf([lines]), kind="imaging_report")["document"]
    run_jobs(app)
    payload = {
        "title": " MRT  Schädel nativ ",
        "performed_on": "12.03.2026",
        "provider_name": "Synthetische Radiologie",
        "findings_summary": "  Kein Nachweis einer synthetischen\nAuffälligkeit.  ",
    }
    response = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "procedures.befund", "payload": payload, "documentId": doc["id"]},
    )
    assert response.status_code == 201, response.text
    capture = response.json()
    assert capture["payload"]["performed_on"] == "2026-03-12"
    assert capture["payload"]["title"] == "MRT Schädel nativ"
    assert capture["payload"]["findings_summary"] == "Kein Nachweis einer synthetischen\nAuffälligkeit."
    checks = {(c["item"], c["rule"]): c["status"] for c in capture["checks"]}
    assert checks[("/title", "verbatim")] == "ok"
    assert checks[("/findings_summary", "verbatim")] == "ok"
    assert checks[("/kind", "kind_present")] == "warn"
    assert checks[("/performed_on", "date_not_future")] == "ok"

    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied" and applied["appliedRefs"][0]["type"] == "procedure"
    rows = admin_client.get("/api/v1/procedures", params={"person_id": person["id"]}).json()["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "other" and row["origin"] == "capture" and row["performedOn"] == "2026-03-12"
    assert row["providerText"] == "Synthetische Radiologie" and row["reports"][0]["id"] == doc["id"]

    # no date -> fail check, apply refused (the date is never invented)
    undated = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "procedures.befund", "payload": {"title": "Erfunden", "kind": "ct"}},
    ).json()
    checks = {(c["item"], c["rule"]): c["status"] for c in undated["checks"]}
    assert checks[("/performed_on", "date_present")] == "fail"
    refused = admin_client.post(f"/api/v1/capture/{undated['id']}/apply")
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "missing_date"
    future = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "procedures.befund", "payload": {"performed_on": "2099-01-01"}},
    ).json()
    checks = {(c["item"], c["rule"]): c["status"] for c in future["checks"]}
    assert checks[("/performed_on", "date_not_future")] == "fail" and checks[("/title", "title_present")] == "warn"


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    persons = {key: create_person(admin_client, f"Demo {key}")["id"] for key in ("mara", "jonas")}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        assert session.query(Procedure).count() > 0
    statements = admin_client.post(
        "/api/v1/thea/statements", json={"module": "procedures", "screen": "list", "personId": persons["mara"]}
    ).json()["statements"]
    assert statements
