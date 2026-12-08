"""Conditions module: CRUD, access, links, contracts (timeline, Thea, export, summary, search), capture, demo.
Synthetic data only."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.conditions.demo import seed_demo
from app.modules.conditions.icd10gm import ParsedCode, import_codes
from app.modules.conditions.models import Condition
from tests.helpers import create_person, make_pdf, upload


def _create(client: TestClient, person_id: str, **extra: object) -> dict:
    body = {"personId": person_id, "displayText": "Synthetische Diagnose", "status": "active", **extra}
    response = client.post("/api/v1/conditions", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_crud_partial_dates_and_filters(admin_client: TestClient, person: dict) -> None:
    created = _create(admin_client, person["id"], icd10Code="  j45.0   G ", onset="03.2019", recordedOn="2026-03-12")
    assert created["icd10Code"] == "j45.0 G"  # kept as printed (only whitespace collapsed)
    assert created["onset"] == "2019-03"
    assert created["origin"] == "manual" and created["sources"] == []

    assert (
        admin_client.post(
            "/api/v1/conditions", json={"personId": person["id"], "displayText": "x", "onset": "2019-13"}
        ).status_code
        == 422
    )
    assert (
        admin_client.post(
            "/api/v1/conditions", json={"personId": person["id"], "displayText": "x", "status": "maybe"}
        ).status_code
        == 422
    )

    second = _create(admin_client, person["id"], displayText="Zweite Diagnose", status="suspected")
    listed = admin_client.get("/api/v1/conditions", params={"person_id": person["id"]}).json()
    assert listed["total"] == 2
    only = admin_client.get("/api/v1/conditions", params={"person_id": person["id"], "status": "suspected"}).json()
    assert [c["id"] for c in only["items"]] == [second["id"]]
    found = admin_client.get("/api/v1/conditions", params={"person_id": person["id"], "q": "j45"}).json()
    assert found["total"] == 1

    before = created["statusChangedAt"]
    patched = admin_client.patch(f"/api/v1/conditions/{created['id']}", json={"status": "resolved", "resolved": "2024"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "resolved" and patched.json()["resolved"] == "2024"
    assert patched.json()["statusChangedAt"] >= before
    assert admin_client.patch(f"/api/v1/conditions/{created['id']}", json={"displayText": None}).status_code == 400

    assert admin_client.get(f"/api/v1/conditions/{created['id']}").json()["status"] == "resolved"
    assert admin_client.delete(f"/api/v1/conditions/{created['id']}").status_code == 204
    assert admin_client.get(f"/api/v1/conditions/{created['id']}").status_code == 404


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    condition = _create(admin_client, person["id"])
    response = member_client.get("/api/v1/conditions", params={"person_id": person["id"]})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"/api/v1/conditions/{condition['id']}").status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/conditions", params={"person_id": person["id"]}).json()["total"] == 1
    denied = member_client.post("/api/v1/conditions", json={"personId": person["id"], "displayText": "x"})
    assert denied.status_code == 403
    assert member_client.patch(f"/api/v1/conditions/{condition['id']}", json={"note": "x"}).status_code == 403


def test_source_documents_via_core_links(admin_client: TestClient, person: dict) -> None:
    other = create_person(admin_client, "Otto Beispiel")
    doc = upload(admin_client, person["id"], make_pdf([["Arztbrief", "Diagnose: Synthetisch"]]), kind="letter")[
        "document"
    ]
    foreign = upload(admin_client, other["id"], make_pdf([["Fremd"]]), filename="fremd.pdf", kind="letter")["document"]
    condition = _create(admin_client, person["id"], sourceDocumentId=doc["id"])
    assert [s["id"] for s in condition["sources"]] == [doc["id"]]
    links = admin_client.get("/api/v1/links", params={"type": "condition", "id": condition["id"]}).json()
    assert links["items"][0]["relation"] == "source" and links["items"][0]["toId"] == doc["id"]

    bad = admin_client.post(f"/api/v1/conditions/{condition['id']}/sources", json={"documentId": foreign["id"]})
    assert bad.status_code == 400
    removed = admin_client.delete(f"/api/v1/conditions/{condition['id']}/sources/{doc['id']}")
    assert removed.status_code == 200 and removed.json()["sources"] == []
    again = admin_client.post(f"/api/v1/conditions/{condition['id']}/sources", json={"documentId": doc["id"]})
    assert again.status_code == 201 and len(again.json()["sources"]) == 1
    admin_client.delete(f"/api/v1/conditions/{condition['id']}")
    assert admin_client.get("/api/v1/links", params={"type": "condition", "id": condition["id"]}).json()["total"] == 0


def test_contracts(admin_client: TestClient, person: dict) -> None:
    active = _create(admin_client, person["id"], displayText="Asthma (synthetisch)", icd10Code="J45.0 G", onset="2019")
    suspected = _create(
        admin_client, person["id"], displayText="Verdacht synthetisch", status="suspected", recordedOn="2025-01-10"
    )
    _create(admin_client, person["id"], displayText="Ausgeschlossen synthetisch", status="excluded")

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    event = next(e for e in timeline["items"] if e["id"] == f"conditions:condition:{active['id']}")
    assert event["at"].startswith("2019-01-01") and event["kind"] == "condition"

    ctx = {"module": "conditions", "screen": "list", "personId": person["id"]}
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    counts = next(s for s in statements if s["kind"] == "fakt" and "aktive" in s["text"])
    assert "1 aktive" in counts["text"] and counts["sources"][0]["id"] == "Q1"
    suspicion = next(s for s in statements if "Verdacht laut Befund" in s["text"] and "10.01.2025" in s["text"])
    assert suspicion["actions"][0]["kind"] == "arztfrage_vorschlagen"

    detail_ctx = {**ctx, "screen": "detail", "selection": {"type": "condition", "id": suspected["id"]}}
    detail = admin_client.post("/api/v1/thea/statements", json=detail_ctx).json()["statements"]
    assert any(s["kind"] == "hinweis" and "kein Quelldokument" in s["text"] for s in detail)
    assert not any("aktive Diagnosen" in s["text"] for s in detail)

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert len(export["modules"]["conditions"]["conditions_condition"]) == 3

    emergency = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    section = next(s for s in emergency["sections"] if s["key"] == "conditions_active")
    assert [i["label"] for i in section["items"]] == ["Asthma (synthetisch)"]
    assert section["items"][0]["value"] == "J45.0 G"
    visit = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in visit["sections"] if s["key"] == "conditions")
    assert len(section["items"]) == 2 and any(i["tone"] == "beachten" for i in section["items"])

    hits = admin_client.get("/api/v1/search", params={"q": "J45"}).json()["items"]
    assert any(h["type"] == "condition" and h["id"] == active["id"] for h in hits)

    note = admin_client.post("/api/v1/notes", json={"targetType": "condition", "targetId": active["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == person["id"]


def test_thea_flags_unknown_icd_code(admin_client: TestClient, app: FastAPI, person: dict) -> None:
    with app.state.db.session() as session:
        import_codes(session, [ParsedCode("J45.0", "Synthetischer Titel")], version="2099", source_format="text")
        session.commit()
    known = _create(admin_client, person["id"], icd10Code="J45.0 G")
    unknown = _create(admin_client, person["id"], displayText="Andere", icd10Code="Q99.9")
    assert known["icd10Title"] == "Synthetischer Titel" and unknown["icd10Title"] is None
    ctx = {"module": "conditions", "screen": "detail", "personId": person["id"]}
    for row, expect in ((known, False), (unknown, True)):
        body = {**ctx, "selection": {"type": "condition", "id": row["id"]}}
        statements = admin_client.post("/api/v1/thea/statements", json=body).json()["statements"]
        flagged = any(s["kind"] == "pruefhinweis" and "2099" in s["text"] for s in statements)
        assert flagged is expect


def test_capture_arztbrief(admin_client: TestClient, app: FastAPI, person: dict, run_jobs) -> None:
    lines = [
        "Synthetische Klinik",
        "Diagnosen:",
        "Asthma bronchiale J45.0 G",
        "V.a. Synthese-Syndrom",
        "Z.n. Fraktur S52.5",
    ]
    doc = upload(admin_client, person["id"], make_pdf([lines]), kind="letter")["document"]
    run_jobs(app)
    payload = {
        "document_date": "12.03.2026",
        "provider_name": "Synthetische Klinik",
        "diagnoses": [
            {"text": "Asthma  bronchiale", "icd10_code": "j45.0 g"},
            {"text": "V.a. Synthese-Syndrom"},
            {"text": "Z.n. Fraktur", "icd10_code": "S52.5", "status_text": "Z.n."},
            {"text": "Erfunden", "onset": "2099"},
            {"text": "Ausgelassen", "include": False},
        ],
    }
    response = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "conditions.arztbrief", "payload": payload, "documentId": doc["id"]},
    )
    assert response.status_code == 201, response.text
    capture = response.json()
    items = capture["payload"]["diagnoses"]
    assert capture["payload"]["document_date"] == "2026-03-12"
    assert items[0]["icd10_code"] == "J45.0 G" and items[0]["status"] == "active"
    assert items[1]["status"] == "suspected"
    assert items[2]["status"] is None  # "Z.n." is never mapped automatically
    checks = {(c["item"], c["rule"]): c["status"] for c in capture["checks"]}
    assert checks[("/diagnoses/0/text", "verbatim")] == "ok"
    assert checks[("/diagnoses/0/icd10_code", "verbatim")] == "ok"
    assert checks[("/diagnoses/3/text", "verbatim")] == "warn"
    assert checks[("/diagnoses/3/onset", "date_not_future")] == "fail"
    assert checks[("/diagnoses/2/status", "status_present")] == "warn"

    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied" and len(applied["appliedRefs"]) == 4
    rows = admin_client.get("/api/v1/conditions", params={"person_id": person["id"]}).json()["items"]
    asthma = next(r for r in rows if r["icd10Code"] == "J45.0 G")
    assert asthma["origin"] == "capture" and asthma["recordedOn"] == "2026-03-12"
    assert asthma["providerText"] == "Synthetische Klinik" and asthma["sources"][0]["id"] == doc["id"]

    # applying the same letter again does not duplicate
    again = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "conditions.arztbrief", "payload": payload, "documentId": doc["id"]},
    ).json()
    admin_client.post(f"/api/v1/capture/{again['id']}/apply")
    assert admin_client.get("/api/v1/conditions", params={"person_id": person["id"]}).json()["total"] == 4


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    persons = {key: create_person(admin_client, f"Demo {key}")["id"] for key in ("mara", "jonas", "lina")}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        assert session.query(Condition).count() > 0
    statements = admin_client.post(
        "/api/v1/thea/statements", json={"module": "conditions", "screen": "list", "personId": persons["mara"]}
    ).json()["statements"]
    assert statements
