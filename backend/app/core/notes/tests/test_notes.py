"""Notes: tag rules, filters, resolved targets, tags/counts, 409 conflicts, access, Thea, demo."""

from __future__ import annotations

import datetime as dt

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.notes.demo import seed_demo
from app.core.notes.models import Note
from tests.helpers import create_person, make_pdf, upload


def _note(client: TestClient, person: dict, text: str = "Synthetische Notiz", **extra: object) -> dict:
    body = {"targetType": "person", "targetId": person["id"], "text": text, **extra}
    response = client.post("/api/v1/notes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_tag_normalisation_and_limits(admin_client: TestClient, person: dict) -> None:
    note = _note(admin_client, person, tags=[" Arztfrage", "arztfrage", "Zähne", ""])
    assert note["tags"] == ["Arztfrage", "Zähne"]
    too_long = admin_client.post(
        "/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "tags": ["x" * 41]}
    )
    assert too_long.status_code == 422
    comma = admin_client.post("/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "tags": ["a,b"]})
    assert comma.status_code == 422
    many = admin_client.post(
        "/api/v1/notes", json={"targetType": "person", "targetId": person["id"], "tags": [f"t{i}" for i in range(13)]}
    )
    assert many.status_code == 422


def test_filters_resolve_tags_counts(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    document = upload(admin_client, person["id"], make_pdf(), title="Brief Synth")["document"]
    _note(admin_client, person, "Erste Frage zum Termin", tags=["arztfrage"], level="flagged")
    _note(admin_client, person, "Zweite Notiz", level="interesting", tags=["Arztfrage", "kasse"])
    admin_client.post(
        "/api/v1/notes",
        json={
            "targetType": "document",
            "targetId": document["id"],
            "text": "Seite drei markiert",
            "anchor": {"page": 3},
        },
    )
    listed = admin_client.get("/api/v1/notes", params={"person_id": person["id"], "resolve": True, "order": "newest"})
    items = listed.json()["items"]
    assert listed.json()["total"] == 3 and items[0]["text"] == "Seite drei markiert"
    assert items[0]["targetLabel"] == "Brief Synth" and items[0]["targetUrl"] == f"/documents/{document['id']}"
    assert items[0]["anchor"] == {"page": 3}

    def total(**params: object) -> int:
        return admin_client.get("/api/v1/notes", params=params).json()["total"]

    assert total(tag="ARZTFRAGE") == 2
    assert total(level="flagged") == 1
    assert total(q="termin") == 1
    assert total(target_type="document", target_id=document["id"]) == 1
    tags = admin_client.get("/api/v1/notes/tags").json()
    assert tags[0] == {"tag": "arztfrage", "count": 2} and {"tag": "kasse", "count": 1} in tags
    counts = admin_client.get("/api/v1/notes/counts", params={"person_id": person["id"]}).json()
    assert counts == {"total": 3, "info": 1, "interesting": 1, "flagged": 1}


def test_version_conflict_returns_current(admin_client: TestClient, person: dict) -> None:
    note = _note(admin_client, person, "Ausgangstext")
    first = admin_client.patch(
        f"/api/v1/notes/{note['id']}", json={"version": 1, "text": "Von Gerät A", "level": "flagged"}
    )
    assert first.status_code == 200 and first.json()["version"] == 2
    stale = admin_client.patch(f"/api/v1/notes/{note['id']}", json={"version": 1, "text": "Von Gerät B"})
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["code"] == "version_conflict" and detail["current"]["text"] == "Von Gerät A"
    assert detail["current"]["version"] == 2 and detail["current"]["level"] == "flagged"
    keep_mine = admin_client.patch(f"/api/v1/notes/{note['id']}", json={"version": 2, "text": "Von Gerät B"})
    assert keep_mine.status_code == 200 and keep_mine.json()["version"] == 3
    delete_stale = admin_client.delete(f"/api/v1/notes/{note['id']}", params={"version": 2})
    assert delete_stale.status_code == 409 and delete_stale.json()["detail"]["current"]["version"] == 3
    assert admin_client.delete(f"/api/v1/notes/{note['id']}", params={"version": 3}).status_code == 204


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    note = _note(admin_client, person)
    assert member_client.get(f"/api/v1/notes/{note['id']}").status_code == 403
    assert member_client.get("/api/v1/notes").json()["total"] == 0
    assert member_client.get("/api/v1/notes/counts").json()["total"] == 0
    assert member_client.get("/api/v1/notes/tags", params={"person_id": person["id"]}).status_code == 403
    grant(person["id"], "read")
    assert member_client.get("/api/v1/notes").json()["total"] == 1
    assert member_client.patch(f"/api/v1/notes/{note['id']}", json={"version": 1, "text": "x"}).status_code == 403


def test_thea_notes(admin_client: TestClient, person: dict) -> None:
    _note(admin_client, person, "Frage für die Ärztin", tags=["arztfrage"])
    _note(admin_client, person, "Auffällig markiert", level="flagged")
    response = admin_client.post(
        "/api/v1/thea/statements", json={"module": "notes", "screen": "list", "personId": person["id"]}
    )
    statements = response.json()["statements"]
    kinds = {s["kind"] for s in statements}
    assert {"arztfrage", "hinweis"} <= kinds
    question = next(s for s in statements if s["kind"] == "arztfrage")
    assert question["sources"][0]["ref"]["type"] == "note" and "Ärztin" not in question["text"]
    family = admin_client.post("/api/v1/thea/statements", json={"module": "notes", "screen": "list"}).json()
    assert family["statements"] and all(not s["sources"] for s in family["statements"])
    other = create_person(admin_client, "Ben Beispiel")
    empty = admin_client.post(
        "/api/v1/thea/statements", json={"module": "notes", "screen": "list", "personId": other["id"]}
    )
    assert empty.json()["statements"][0]["kind"] == "hinweis"


def test_export_contains_notes(admin_client: TestClient, person: dict) -> None:
    _note(admin_client, person, "Exportnotiz")
    bundle = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert bundle["modules"]["notes"]["note"][0]["text"] == "Exportnotiz"


def test_demo_seed(app: FastAPI, admin_client: TestClient) -> None:
    mara = create_person(admin_client, "Mara Beispiel")
    with app.state.db.session() as session:
        seed_demo(session, {"mara": mara["id"]}, dt.date(2026, 12, 3))
        seed_demo(session, {}, dt.date(2026, 12, 3))
        session.commit()
        assert session.query(Note).count() == 1
