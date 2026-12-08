"""Template tests. After copying the module: drop ``extra_plugins=[plugin]`` (use the ``admin_client`` /
``person`` fixtures directly) - real modules are discovered automatically.

Fixtures come from backend/conftest.py; synthetic data helpers from tests/helpers.py.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.modules._template.plugin import plugin
from tests.helpers import ORIGIN, PASSWORD, create_person


@pytest.fixture
def tclient(make_app) -> Iterator[TestClient]:
    app = make_app(extra_plugins=[plugin])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def test_crud_and_contracts(tclient: TestClient) -> None:
    person = create_person(tclient, "Ben Beispiel")
    body = {
        "personId": person["id"],
        "title": "Testeintrag",
        "entryDate": "2026-03-12",
        "value": 1.5,
        "dueDate": "2026-12-24",
    }
    created = tclient.post("/api/v1/template/entries", json=body)
    assert created.status_code == 201, created.text
    entry = created.json()
    assert entry["entryDate"] == "2026-03-12"

    listed = tclient.get("/api/v1/template/entries", params={"person_id": person["id"]}).json()
    assert listed["total"] == 1

    timeline = tclient.get("/api/v1/timeline", params={"person_id": person["id"]}).json()
    assert any(e["id"] == f"template:template_entry:{entry['id']}" for e in timeline["items"])

    ctx = {"module": "template", "screen": "list", "personId": person["id"]}
    statements = tclient.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    assert len(statements) == 1 and statements[0]["sources"][0]["id"] == "Q1"
    assert "12.03.2026" in statements[0]["text"]

    export = tclient.get("/api/v1/export", params={"person_id": person["id"]}).json()
    assert len(export["modules"]["template"]["template_entry"]) == 1

    summary = tclient.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    assert any(s["key"] == "template" for s in summary["sections"])

    assert tclient.get("/api/v1/search", params={"q": "Testein"}).json()["total"] >= 1

    synced = tclient.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()
    assert synced["created"] == 1
    assert tclient.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()["created"] == 0

    note = tclient.post("/api/v1/notes", json={"targetType": "template_entry", "targetId": entry["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == person["id"]


def test_capture_schema(tclient: TestClient) -> None:
    person = create_person(tclient, "Cara Beispiel")
    payload = {"items": [{"title": "Aus Dokument", "entry_date": "2099-01-01"}]}
    capture = tclient.post(
        "/api/v1/capture", json={"personId": person["id"], "kind": "template.entries", "payload": payload}
    )
    assert capture.status_code == 201, capture.text
    data = capture.json()
    assert data["status"] == "review"
    assert any(c["rule"] == "date_not_future" and c["status"] == "fail" for c in data["checks"])
    applied = tclient.post(f"/api/v1/capture/{data['id']}/apply").json()
    assert applied["status"] == "applied" and applied["appliedRefs"][0]["type"] == "template_entry"


def test_member_without_grant_is_blocked(tclient: TestClient, make_app) -> None:
    person = create_person(tclient, "Dora Beispiel")
    tclient.post("/api/v1/auth/users", json={"username": "gast", "password": PASSWORD, "role": "member"})
    tclient.post("/api/v1/auth/logout")
    tclient.post("/api/v1/auth/login", json={"username": "gast", "password": PASSWORD})
    response = tclient.get("/api/v1/template/entries", params={"person_id": person["id"]})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "person_access_denied"
