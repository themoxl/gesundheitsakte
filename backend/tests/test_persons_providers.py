from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.persons.models import Person
from tests.helpers import create_person


def test_person_crud(admin_client: TestClient) -> None:
    anna = create_person(
        admin_client, "Anna Müller", birthDate="2015-05-01", emergencyContacts=[{"name": "Opa", "phone": "0123"}]
    )
    assert anna["slug"] == "anna-mueller" and anna["color"] == "person-1"
    second = create_person(admin_client, "Anna Müller")
    assert second["slug"] == "anna-mueller-2" and second["color"] == "person-2"

    updated = admin_client.patch(f"/api/v1/persons/{anna['id']}", json={"bloodGroup": "0+", "color": "#aabbcc"})
    assert updated.status_code == 200
    assert updated.json()["bloodGroup"] == "0+" and updated.json()["slug"] == "anna-mueller"
    assert admin_client.patch(f"/api/v1/persons/{anna['id']}", json={"color": "red"}).status_code == 422

    wrong = admin_client.delete(f"/api/v1/persons/{anna['id']}", params={"confirm": "nope"})
    assert wrong.status_code == 409
    assert admin_client.delete(f"/api/v1/persons/{anna['id']}", params={"confirm": "anna-mueller"}).status_code == 204
    assert admin_client.get(f"/api/v1/persons/{anna['id']}").status_code == 404
    assert admin_client.get("/api/v1/persons").json()["total"] == 1


def test_data_version_bumps_on_person_owned_changes(admin_client: TestClient, person: dict, app: FastAPI) -> None:
    before = admin_client.get(f"/api/v1/persons/{person['id']}").json()["dataVersion"]
    body = {"personId": person["id"], "targetType": "person", "targetId": person["id"], "text": "Notiz"}
    assert admin_client.post("/api/v1/notes", json=body).status_code == 201
    with app.state.db.session() as session:
        assert session.get(Person, person["id"]).data_version > before


def test_provider_crud(admin_client: TestClient) -> None:
    created = admin_client.post(
        "/api/v1/providers", json={"name": "Synthetisches Labor", "kind": "labor", "phone": "0000"}
    )
    assert created.status_code == 201
    provider = created.json()
    assert admin_client.get("/api/v1/providers", params={"q": "synth"}).json()["total"] == 1
    assert admin_client.get("/api/v1/providers", params={"kind": "klinik"}).json()["total"] == 0
    patched = admin_client.patch(f"/api/v1/providers/{provider['id']}", json={"specialty": "Labormedizin"})
    assert patched.json()["specialty"] == "Labormedizin"
    assert admin_client.post("/api/v1/providers", json={"name": "X", "kind": "zoo"}).status_code == 422
    assert admin_client.delete(f"/api/v1/providers/{provider['id']}").status_code == 204
    assert admin_client.get(f"/api/v1/providers/{provider['id']}").status_code == 404


def test_emergency_summary(admin_client: TestClient) -> None:
    anna = create_person(admin_client, "Anna", bloodGroup="A+", emergencyContacts=[{"name": "Oma", "phone": "1"}])
    summary = admin_client.get(f"/api/v1/summary/{anna['id']}", params={"purpose": "emergency"})
    assert summary.status_code == 200
    data = summary.json()
    assert data["person"]["bloodGroup"] == "A+"
    keys = [s["key"] for s in data["sections"]]
    assert keys[:2] == ["person", "emergency_contacts"]
    assert admin_client.get(f"/api/v1/summary/{anna['id']}", params={"purpose": "x"}).status_code == 422
