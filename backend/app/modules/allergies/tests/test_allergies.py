"""Allergies module: CRUD, access, links, contracts (timeline, Thea, export, summary, search), capture, demo.
Synthetic data only."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.allergies.demo import seed_demo
from app.modules.allergies.models import Allergy
from tests.helpers import create_person, make_pdf, upload


def _create(client: TestClient, person_id: str, **extra: object) -> dict:
    body = {"personId": person_id, "substance": "Synthetikum", "category": "medication", **extra}
    response = client.post("/api/v1/allergies", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_crud_validation_and_filters(admin_client: TestClient, person: dict) -> None:
    created = _create(
        admin_client,
        person["id"],
        reaction="Ausschlag",
        severity=" Grad  II ",
        since="05.2019",
        recordedOn="2026-03-12",
    )
    assert created["severity"] == "Grad II"  # as recorded, whitespace collapsed
    assert created["since"] == "2019-05"
    assert created["verification"] == "self_observed" and created["status"] == "active"
    assert created["sources"] == [] and created["origin"] == "manual"

    bad_since = {"personId": person["id"], "substance": "x", "since": "2019-13"}
    assert admin_client.post("/api/v1/allergies", json=bad_since).status_code == 422
    bad_category = {"personId": person["id"], "substance": "x", "category": "insekt"}
    assert admin_client.post("/api/v1/allergies", json=bad_category).status_code == 422
    assert admin_client.post("/api/v1/allergies", json={"personId": person["id"], "substance": ""}).status_code == 422

    food = _create(admin_client, person["id"], substance="Synthetische Nuss", category="food", status="inactive")
    listed = admin_client.get("/api/v1/allergies", params={"person_id": person["id"]}).json()
    assert listed["total"] == 2
    only_active = admin_client.get("/api/v1/allergies", params={"person_id": person["id"], "status": "active"}).json()
    assert [a["id"] for a in only_active["items"]] == [created["id"]]
    only_food = admin_client.get("/api/v1/allergies", params={"person_id": person["id"], "category": "food"}).json()
    assert [a["id"] for a in only_food["items"]] == [food["id"]]
    by_reaction = admin_client.get("/api/v1/allergies", params={"person_id": person["id"], "q": "ausschl"}).json()
    assert by_reaction["total"] == 1

    patched = admin_client.patch(
        f"/api/v1/allergies/{created['id']}", json={"verification": "physician_confirmed", "since": None}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["verification"] == "physician_confirmed" and patched.json()["since"] is None
    assert admin_client.patch(f"/api/v1/allergies/{created['id']}", json={"substance": None}).status_code == 400
    assert admin_client.patch(f"/api/v1/allergies/{created['id']}", json={"providerId": "x" * 32}).status_code == 400

    assert admin_client.delete(f"/api/v1/allergies/{created['id']}").status_code == 204
    assert admin_client.get(f"/api/v1/allergies/{created['id']}").status_code == 404


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    allergy = _create(admin_client, person["id"])
    response = member_client.get("/api/v1/allergies", params={"person_id": person["id"]})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"/api/v1/allergies/{allergy['id']}").status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/allergies", params={"person_id": person["id"]}).json()["total"] == 1
    assert member_client.get(f"/api/v1/allergies/{allergy['id']}").status_code == 200
    denied = member_client.post("/api/v1/allergies", json={"personId": person["id"], "substance": "x"})
    assert denied.status_code == 403
    assert member_client.patch(f"/api/v1/allergies/{allergy['id']}", json={"note": "x"}).status_code == 403
    assert member_client.delete(f"/api/v1/allergies/{allergy['id']}").status_code == 403


def test_source_documents_via_core_links(admin_client: TestClient, person: dict) -> None:
    other = create_person(admin_client, "Otto Beispiel")
    doc = upload(admin_client, person["id"], make_pdf([["Allergiepass", "Synthetikum"]]), kind="allergy_pass")
    foreign = upload(admin_client, other["id"], make_pdf([["Fremd"]]), filename="fremd.pdf", kind="allergy_pass")
    doc_id, foreign_id = doc["document"]["id"], foreign["document"]["id"]
    allergy = _create(admin_client, person["id"], sourceDocumentId=doc_id)
    assert [s["id"] for s in allergy["sources"]] == [doc_id]
    links = admin_client.get("/api/v1/links", params={"type": "allergy", "id": allergy["id"]}).json()
    assert links["items"][0]["relation"] == "source" and links["items"][0]["toId"] == doc_id

    bad = admin_client.post(f"/api/v1/allergies/{allergy['id']}/sources", json={"documentId": foreign_id})
    assert bad.status_code == 400
    bad_create = {"personId": person["id"], "substance": "x", "sourceDocumentId": foreign_id}
    assert admin_client.post("/api/v1/allergies", json=bad_create).status_code == 400
    removed = admin_client.delete(f"/api/v1/allergies/{allergy['id']}/sources/{doc_id}")
    assert removed.status_code == 200 and removed.json()["sources"] == []
    assert admin_client.delete(f"/api/v1/allergies/{allergy['id']}/sources/{doc_id}").status_code == 404
    again = admin_client.post(f"/api/v1/allergies/{allergy['id']}/sources", json={"documentId": doc_id})
    assert again.status_code == 201 and len(again.json()["sources"]) == 1
    admin_client.delete(f"/api/v1/allergies/{allergy['id']}")
    assert admin_client.get("/api/v1/links", params={"type": "allergy", "id": allergy["id"]}).json()["total"] == 0


def test_contracts(admin_client: TestClient, person: dict) -> None:
    observed = _create(
        admin_client, person["id"], substance="Synthetikum A", reaction="Quaddeln", recordedOn="2025-02-01"
    )
    confirmed = _create(
        admin_client,
        person["id"],
        substance="Synthetikum B",
        category="food",
        severity="schwer",
        verification="physician_confirmed",
    )
    _create(admin_client, person["id"], substance="Synthetikum C", status="inactive")

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    event = next(e for e in timeline["items"] if e["id"] == f"allergies:allergy:{observed['id']}")
    assert event["at"].startswith("2025-02-01") and event["kind"] == "allergy"

    ctx = {"module": "allergies", "screen": "list", "personId": person["id"]}
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    counts = next(s for s in statements if "2 aktive" in s["text"])
    assert counts["kind"] == "fakt" and counts["sources"][0]["id"] == "Q1"
    self_obs = [s for s in statements if "selbst beobachtet" in s["text"]]
    assert len(self_obs) == 1 and "Synthetikum A" in self_obs[0]["text"]
    assert self_obs[0]["sources"][0]["ref"]["id"] == observed["id"]

    detail_ctx = {**ctx, "screen": "detail", "selection": {"type": "allergy", "id": confirmed["id"]}}
    detail = admin_client.post("/api/v1/thea/statements", json=detail_ctx).json()["statements"]
    assert any(s["kind"] == "hinweis" and "kein Quelldokument" in s["text"] for s in detail)
    assert not any("aktive" in s["text"] for s in detail)
    assert not any("selbst beobachtet" in s["text"] for s in detail)

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert len(export["modules"]["allergies"]["allergies_allergy"]) == 3

    for purpose in ("emergency", "doctor_visit"):
        summary = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": purpose}).json()
        section = next(s for s in summary["sections"] if s["key"] == "allergies")
        assert section["order"] == 10 and section["titleKey"] == "allergies:summary.allergies"
        assert {i["label"] for i in section["items"]} == {"Synthetikum A", "Synthetikum B"}
        b_item = next(i for i in section["items"] if i["label"] == "Synthetikum B")
        assert b_item["detail"] == "schwer · ärztlich bestätigt"

    hits = admin_client.get("/api/v1/search", params={"q": "Quaddeln"}).json()["items"]
    assert any(h["type"] == "allergy" and h["id"] == observed["id"] for h in hits)

    note = admin_client.post("/api/v1/notes", json={"targetType": "allergy", "targetId": observed["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == person["id"]


def test_thea_detail_with_source(admin_client: TestClient, person: dict) -> None:
    doc = upload(admin_client, person["id"], make_pdf([["Allergiepass"]]), kind="allergy_pass")["document"]
    allergy = _create(admin_client, person["id"], sourceDocumentId=doc["id"])
    body = {
        "module": "allergies",
        "screen": "detail",
        "personId": person["id"],
        "selection": {"type": "allergy", "id": allergy["id"]},
    }
    statements = admin_client.post("/api/v1/thea/statements", json=body).json()["statements"]
    source = next(s for s in statements if s["text"].startswith("Quelle:"))
    assert source["sources"][0]["ref"] == {
        "type": "document",
        "id": doc["id"],
        "label": source["sources"][0]["ref"]["label"],
        "url": f"/documents/{doc['id']}",  # filled from the entity registry
    }
    assert source["actions"][0]["kind"] == "oeffnen"


def test_capture_allergiepass(admin_client: TestClient, app: FastAPI, person: dict, run_jobs) -> None:
    lines = ["Allergiepass", "Synthetische Allergologie", "Synthetikum Alpha - Urtikaria", "Synthetikum Beta"]
    doc = upload(admin_client, person["id"], make_pdf([lines]), kind="allergy_pass")["document"]
    run_jobs(app)
    existing = _create(admin_client, person["id"], substance="synthetikum beta", category="food")
    payload = {
        "issued_on": "12.03.2026",
        "issuer": "Synthetische  Allergologie",
        "entries": [
            {"substance": "Synthetikum  Alpha", "category": "medication", "reaction": "Urtikaria", "severity": "II"},
            {"substance": "Synthetikum Beta", "test_text": "Prick-Test  positiv"},
            {"substance": "Erfunden", "recorded_on": "2099-01-01"},
            {"substance": "Ausgelassen", "include": False},
        ],
    }
    response = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "allergies.allergiepass", "payload": payload, "documentId": doc["id"]},
    )
    assert response.status_code == 201, response.text
    capture = response.json()
    assert capture["payload"]["issued_on"] == "2026-03-12"
    assert capture["payload"]["issuer"] == "Synthetische Allergologie"
    entries = capture["payload"]["entries"]
    assert entries[0]["substance"] == "Synthetikum Alpha" and entries[1]["test_text"] == "Prick-Test positiv"
    assert entries[1]["category"] is None  # never guessed
    checks = {(c["item"], c["rule"]): c["status"] for c in capture["checks"]}
    assert checks[("/entries/0/substance", "verbatim")] == "ok"
    assert checks[("/entries/2/substance", "verbatim")] == "warn"
    assert checks[("/entries/1/category", "category_present")] == "warn"
    assert ("/entries/0/category", "category_present") not in checks
    assert checks[("/entries/2/recorded_on", "date_not_future")] == "fail"
    assert checks[("/issued_on", "date_not_future")] == "ok"

    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied" and len(applied["appliedRefs"]) == 3
    assert any(r["id"] == existing["id"] for r in applied["appliedRefs"])  # duplicate linked, not recreated
    rows = admin_client.get("/api/v1/allergies", params={"person_id": person["id"]}).json()["items"]
    assert len(rows) == 3
    alpha = next(r for r in rows if r["substance"] == "Synthetikum Alpha")
    assert alpha["verification"] == "allergy_pass" and alpha["origin"] == "capture"
    assert alpha["recordedOn"] == "2026-03-12" and alpha["providerText"] == "Synthetische Allergologie"
    assert alpha["sources"][0]["id"] == doc["id"]
    invented = next(r for r in rows if r["substance"] == "Erfunden")
    assert invented["category"] == "other"
    beta = next(r for r in rows if r["id"] == existing["id"])
    assert beta["category"] == "food" and beta["sources"][0]["id"] == doc["id"]


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    persons = {key: create_person(admin_client, f"Demo {key}")["id"] for key in ("mara", "jonas", "lina")}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        assert session.query(Allergy).count() > 0
    statements = admin_client.post(
        "/api/v1/thea/statements", json={"module": "allergies", "screen": "list", "personId": persons["mara"]}
    ).json()["statements"]
    assert statements
