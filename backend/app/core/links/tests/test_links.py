"""Links: resolved linked items, types, self/cross-person checks, access."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import create_person, make_pdf, upload


def _link(client: TestClient, a: tuple[str, str], b: tuple[str, str], relation: str = "related"):
    return client.post(
        "/api/v1/links", json={"fromType": a[0], "fromId": a[1], "toType": b[0], "toId": b[1], "relation": relation}
    )


def test_linked_items_resolve_both_directions(admin_client: TestClient, person: dict) -> None:
    letter = upload(admin_client, person["id"], make_pdf([["Brief"]]), "brief.pdf", title="Brief Synth")["document"]
    report = upload(admin_client, person["id"], make_pdf([["Befund"]]), "befund.pdf", title="Befund Synth")["document"]
    created = _link(admin_client, ("document", letter["id"]), ("document", report["id"]), "follow_up")
    assert created.status_code == 201
    assert (
        _link(admin_client, ("document", letter["id"]), ("document", report["id"]), "follow_up").json()["id"]
        == (created.json()["id"])
    )  # idempotent
    out = admin_client.get("/api/v1/links/items", params={"type": "document", "id": letter["id"]}).json()["items"]
    assert out == [
        {
            "linkId": created.json()["id"],
            "relation": "follow_up",
            "direction": "out",
            "type": "document",
            "id": report["id"],
            "label": "Befund Synth",
            "url": f"/documents/{report['id']}",
            "personId": person["id"],
            "exists": True,
            "createdAt": out[0]["createdAt"],
        }
    ]
    back = admin_client.get("/api/v1/links/items", params={"type": "document", "id": report["id"]}).json()["items"]
    assert back[0]["direction"] == "in" and back[0]["id"] == letter["id"]

    admin_client.delete(f"/api/v1/documents/{report['id']}")
    dangling = admin_client.get("/api/v1/links/items", params={"type": "document", "id": letter["id"]}).json()["items"]
    assert dangling[0]["exists"] is False and dangling[0]["url"] is None
    assert admin_client.delete(f"/api/v1/links/{created.json()['id']}").status_code == 204


def test_self_and_cross_person_links_rejected(admin_client: TestClient, person: dict) -> None:
    doc = upload(admin_client, person["id"], make_pdf(), "a.pdf")["document"]
    assert _link(admin_client, ("document", doc["id"]), ("document", doc["id"])).json()["detail"]["code"] == "self_link"
    other = create_person(admin_client, "Ben Beispiel")
    foreign = upload(admin_client, other["id"], make_pdf([["anders"]]), "b.pdf")["document"]
    cross = _link(admin_client, ("document", doc["id"]), ("document", foreign["id"]))
    assert cross.status_code == 400 and cross.json()["detail"]["code"] == "cross_person_link"
    bad = admin_client.post(
        "/api/v1/links",
        json={
            "fromType": "document",
            "fromId": doc["id"],
            "toType": "person",
            "toId": person["id"],
            "relation": "Bad Rel",
        },
    )
    assert bad.status_code == 422


def test_types_and_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    types = {t["name"] for t in admin_client.get("/api/v1/links/types").json()}
    assert {"document", "note", "person", "reminder"} <= types
    doc = upload(admin_client, person["id"], make_pdf(), "a.pdf")["document"]
    _link(admin_client, ("document", doc["id"]), ("person", person["id"]), "source")
    assert member_client.get("/api/v1/links/items", params={"type": "document", "id": doc["id"]}).status_code == 403
    grant(person["id"], "read")
    items = member_client.get("/api/v1/links/items", params={"type": "document", "id": doc["id"]}).json()
    assert items["total"] == 1
    assert member_client.delete(f"/api/v1/links/{items['items'][0]['linkId']}").status_code == 403
