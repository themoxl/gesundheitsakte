from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import make_pdf, upload


def test_note_versioning(admin_client: TestClient, person: dict) -> None:
    document = upload(admin_client, person["id"], make_pdf())["document"]
    body = {
        "targetType": "document",
        "targetId": document["id"],
        "text": "Frage an Ärztin",
        "anchor": {"page": 1, "bbox": [0.1, 0.1, 0.3, 0.2]},
        "tags": ["arztfrage"],
        "level": "flagged",
    }
    created = admin_client.post("/api/v1/notes", json=body)
    assert created.status_code == 201
    note = created.json()
    assert note["personId"] == person["id"] and note["version"] == 1 and note["anchor"]["page"] == 1

    updated = admin_client.patch(f"/api/v1/notes/{note['id']}", json={"version": 1, "text": "neu"})
    assert updated.status_code == 200 and updated.json()["version"] == 2
    stale = admin_client.patch(f"/api/v1/notes/{note['id']}", json={"version": 1, "text": "alt"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "version_conflict"
    assert stale.json()["detail"]["current"]["text"] == "neu"

    listed = admin_client.get("/api/v1/notes", params={"target_type": "document", "target_id": document["id"]})
    assert listed.json()["total"] == 1
    assert admin_client.get("/api/v1/notes", params={"tag": "arztfrage"}).json()["total"] == 1

    unknown = admin_client.post("/api/v1/notes", json={"targetType": "nope", "targetId": "1", "text": "x"})
    assert unknown.status_code == 400 and unknown.json()["detail"]["code"] == "unknown_target_type"
    missing = admin_client.post("/api/v1/notes", json={"targetType": "document", "targetId": "missing"})
    assert missing.status_code == 404


def test_links(admin_client: TestClient, person: dict) -> None:
    document = upload(admin_client, person["id"], make_pdf())["document"]
    body = {
        "fromType": "person",
        "fromId": person["id"],
        "toType": "document",
        "toId": document["id"],
        "relation": "source",
    }
    first = admin_client.post("/api/v1/links", json=body)
    assert first.status_code == 201
    again = admin_client.post("/api/v1/links", json=body)
    assert again.json()["id"] == first.json()["id"]  # idempotent
    listed = admin_client.get("/api/v1/links", params={"type": "document", "id": document["id"]}).json()
    assert listed["total"] == 1
    assert admin_client.delete(f"/api/v1/links/{first.json()['id']}").status_code == 204


def test_settings(admin_client: TestClient, member_client: TestClient) -> None:
    values = admin_client.get("/api/v1/settings").json()["values"]
    assert values["theme"] == "daemmerung" and values["language"] == "de" and values["ai.local_only"] is True

    response = member_client.put("/api/v1/settings/user", json={"values": {"theme": "polarlicht"}})
    assert response.status_code == 200 and response.json()["values"]["theme"] == "polarlicht"
    assert admin_client.get("/api/v1/settings").json()["values"]["theme"] == "daemmerung"

    assert member_client.put("/api/v1/settings/user", json={"values": {"theme": "pink"}}).status_code == 400
    assert member_client.put("/api/v1/settings/user", json={"values": {"ai.local_only": False}}).status_code == 400
    assert member_client.put("/api/v1/settings/global", json={"values": {"ai.local_only": False}}).status_code == 403

    response = admin_client.put("/api/v1/settings/global", json={"values": {"ai.local_only": False}})
    assert response.status_code == 200 and response.json()["values"]["ai.local_only"] is False
    reset = member_client.put("/api/v1/settings/user", json={"values": {"theme": None}})
    assert reset.json()["values"]["theme"] == "daemmerung"
