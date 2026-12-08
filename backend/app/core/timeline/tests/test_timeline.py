"""Timeline: person and family view, overview counts, access, Thea."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.helpers import create_person, make_pdf, upload


def test_person_family_and_overview(admin_client: TestClient, person: dict, app: FastAPI, run_jobs) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    upload(admin_client, person["id"], make_pdf([["a"]]), "a.pdf", kind="letter", document_date="2024-03-01")
    upload(admin_client, person["id"], make_pdf([["b"]]), "b.pdf", kind="letter", document_date="2026-01-05")
    upload(admin_client, other["id"], make_pdf([["c"]]), "c.pdf", document_date="2025-05-05")

    own = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    assert own["total"] == 2 and own["items"][0]["at"].startswith("2026-01-05")
    ranged = admin_client.get(
        "/api/v1/timeline", params={"person_id": person["id"], "start": "2025-01-01T00:00:00Z"}
    ).json()
    assert ranged["total"] == 1

    family = admin_client.get("/api/v1/timeline/family").json()
    assert family["total"] == 3 and {e["personId"] for e in family["items"]} == {person["id"], other["id"]}
    only_ben = admin_client.get("/api/v1/timeline/family", params={"person_ids": other["id"]}).json()
    assert only_ben["total"] == 1

    overview = admin_client.get("/api/v1/timeline/overview", params={"person_id": person["id"]}).json()
    assert overview["total"] == 2
    assert [y["year"] for y in overview["years"]] == [2026, 2024]
    assert overview["modules"] == [{"module": "documents", "count": 2}]
    assert overview["first"].startswith("2024-03-01") and overview["last"].startswith("2026-01-05")
    assert admin_client.get("/api/v1/timeline/overview").json()["total"] == 3
    assert admin_client.get("/api/v1/timeline/overview", params={"modules": "labs"}).json()["total"] == 0


def test_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    other = create_person(admin_client, "Ben Beispiel")
    upload(admin_client, person["id"], make_pdf(), "a.pdf")
    upload(admin_client, other["id"], make_pdf([["x"]]), "b.pdf")
    assert member_client.get("/api/v1/timeline", params={"person_id": person["id"]}).status_code == 403
    assert member_client.get("/api/v1/timeline/family").json()["total"] == 0
    grant(person["id"], "read")
    assert member_client.get("/api/v1/timeline/family").json()["total"] == 1
    assert member_client.get("/api/v1/timeline/family", params={"person_ids": other["id"]}).status_code == 403
    assert member_client.get("/api/v1/timeline/overview", params={"person_id": other["id"]}).status_code == 403


def test_thea_timeline(admin_client: TestClient, person: dict) -> None:
    first = upload(admin_client, person["id"], make_pdf([["a"]]), "a.pdf", document_date="2025-01-10")["document"]
    last = upload(admin_client, person["id"], make_pdf([["b"]]), "b.pdf", document_date="2026-02-10")["document"]

    def statements(**ctx: object) -> list[dict]:
        response = admin_client.post("/api/v1/thea/statements", json={"module": "timeline", "screen": "list", **ctx})
        assert response.status_code == 200, response.text
        return response.json()["statements"]

    result = statements(personId=person["id"])
    count = result[0]
    assert count["kind"] == "fakt" and "2 Einträge" in count["text"] and count["sources"]
    span = next(s for s in result if "reichen" in s["text"])
    assert [s["ref"]["id"] for s in span["sources"]] == [first["id"], last["id"]]
    assert [s["id"] for s in span["sources"]] == ["Q1", "Q2"]

    ranged = statements(personId=person["id"], range={"from": "2026-01-01", "to": "2026-12-31"})
    assert "Im Zeitraum: 1 Einträge" in ranged[0]["text"]
    selected = statements(personId=person["id"], selection={"type": "document", "id": last["id"]})
    assert any(s["text"].startswith("Ausgewählt:") for s in selected)
    family = statements()
    assert family and family[0]["kind"] == "hinweis" and not family[0]["sources"]
