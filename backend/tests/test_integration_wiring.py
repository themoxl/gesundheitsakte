"""Cross-module wiring after the integration: modules talk only through contracts (entity types, summary,
ingest), and the demo files of ``demo/imports`` are readable by the importers they were made for."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from tests.helpers import ORIGIN, PASSWORD, create_person

IMPORTS = REPO_ROOT / "demo" / "imports"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def full_app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def full_client(full_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(full_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


@pytest.mark.parametrize("name", ["blutdruck-format-a.xlsx", "blutdruck-format-b.xlsx"])
def test_demo_blood_pressure_tables_import(full_client: TestClient, name: str) -> None:
    person = create_person(full_client, "Synthetische Person")
    content = (IMPORTS / name).read_bytes()
    files = {"file": (name, content, XLSX)}
    preview = full_client.post("/api/v1/vitals/import/preview", data={"person_id": person["id"]}, files=files)
    assert preview.status_code == 200, preview.text
    counts = preview.json()["counts"]
    assert counts["new"] > 0 and counts["error"] == 0, counts
    commit = full_client.post("/api/v1/vitals/import/commit", data={"person_id": person["id"]}, files=files)
    assert commit.status_code == 201, commit.text
    assert commit.json()["createdCount"] == counts["new"]
    overview = full_client.get("/api/v1/vitals/overview", params={"person_id": person["id"]}).json()
    assert next(o for o in overview if o["type"] == "bp")["count"] > 0


def test_demo_health_auto_export_ingest(full_client: TestClient) -> None:
    person = create_person(full_client, "Synthetische Person")
    token = full_client.post(
        "/api/v1/auth/tokens", json={"name": "Health Auto Export", "scopes": ["ingest"], "personId": person["id"]}
    ).json()["token"]
    payload = json.loads((IMPORTS / "health-auto-export.json").read_text(encoding="utf-8"))
    response = full_client.post(
        "/api/v1/ingest/health-auto-export", json=payload, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["accepted"] > 0 and response.json()["rejected"] == 0


def test_episode_administration_resolves_a_medication(full_client: TestClient) -> None:
    person = create_person(full_client, "Synthetische Person")
    medication = full_client.post(
        "/api/v1/medications/medications", json={"personId": person["id"], "name": "Testmittel Beispiel 400 mg"}
    )
    assert medication.status_code == 201, medication.text
    med = medication.json()
    at = datetime(2026, 11, 30, 8, 0, tzinfo=UTC).isoformat()
    created = full_client.post(
        "/api/v1/episodes/administrations",
        json={
            "personId": person["id"],
            "at": at,
            "medicationLabel": "Testmittel",
            "refType": "medication",
            "refId": med["id"],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["refLabel"] and body["refUrl"] == f"/medications?medication={med['id']}"


def test_emergency_summary_items_link_to_their_module(full_client: TestClient) -> None:
    person = create_person(full_client, "Synthetische Person")
    allergy = full_client.post(
        "/api/v1/allergies", json={"personId": person["id"], "substance": "Testsubstanz", "category": "medication"}
    )
    assert allergy.status_code == 201, allergy.text
    summary = full_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    items = [item for section in summary["sections"] for item in section["items"]]
    allergy_item = next(i for i in items if i["sourceRef"] and i["sourceRef"]["type"] == "allergy")
    assert allergy_item["url"] == f"/allergies/{allergy.json()['id']}"
    assert all(i["url"] is None or i["url"].startswith("/") for i in items)
