from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from tests.helpers import ORIGIN, PASSWORD, create_person

VITALS = """
schema: observations/v1
category: vital-signs
source: "FHIR Vital Signs (synthetic test catalog)"
codes:
  - id: bp_systolic
    loinc: "8480-6"
    names: {de: Blutdruck systolisch, en: Systolic blood pressure}
    canonical_unit: mm[Hg]
    plausible: {min: 40, max: 300}
    aliases: {de: [SYS], en: [SBP]}
  - id: body_temperature
    loinc: "8310-5"
    names: {de: Körpertemperatur, en: Body temperature}
    canonical_unit: Cel
units:
  - {raw: mmHg, ucum: "mm[Hg]"}
  - {raw: "°C", ucum: Cel}
"""


@pytest.fixture
def catalog_client(make_app, settings: Settings) -> Iterator[TestClient]:
    (Path(settings.catalog_dir) / "observations" / "vitals.yaml").write_text(VITALS, encoding="utf-8")
    with TestClient(make_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        yield client


def _token(client: TestClient, **body: object) -> str:
    response = client.post("/api/v1/auth/tokens", json={"name": "HA", "scopes": ["ingest"], **body})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def test_ingest_token_auth_and_dedupe(catalog_client: TestClient) -> None:
    client = catalog_client
    person = create_person(client, "Anna")
    raw = TestClient(client.app, base_url=ORIGIN)  # no cookies, no Origin - like Home Assistant
    payload = {
        "person_id": person["id"],
        "observations": [
            {"code": "bp_systolic", "value": 128, "unit": "mmHg", "effective_at": "2026-12-03T07:30:00Z"},
            {"code": "body_temperature", "value": 38.4, "effective_at": "2026-12-03T08:00:00Z", "source_ref": "t1"},
            {"code": "unknown", "value": 1, "effective_at": "2026-12-03T08:00:00Z"},
        ],
    }
    assert raw.post("/api/v1/ingest/observations", json=payload).status_code == 401
    bad = raw.post("/api/v1/ingest/observations", json=payload, headers={"Authorization": "Bearer ga_wrong"})
    assert bad.status_code == 401 and bad.json()["detail"]["code"] == "invalid_token"

    wrong_scope = client.post("/api/v1/auth/tokens", json={"name": "x", "scopes": ["export"]}).json()["token"]
    scope_headers = {"Authorization": f"Bearer {wrong_scope}"}
    forbidden = raw.post("/api/v1/ingest/observations", json=payload, headers=scope_headers)
    assert forbidden.status_code == 403 and forbidden.json()["detail"]["code"] == "insufficient_scope"

    headers = {"Authorization": f"Bearer {_token(client)}"}
    first = raw.post("/api/v1/ingest/observations", json=payload, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["accepted"] == 2 and first.json()["rejected"] == 1
    second = raw.post("/api/v1/ingest/observations", json=payload, headers=headers).json()
    assert second["accepted"] == 0 and second["duplicates"] == 2

    values = client.get("/api/v1/observations", params={"person_id": person["id"]}).json()
    assert values["total"] == 2
    systolic = next(v for v in values["items"] if v["code"] == "bp_systolic")
    assert systolic["unit"] == "mm[Hg]" and systolic["source"] == "integration:HA" and systolic["verifiedAt"]
    assert raw.post("/api/v1/ingest/nope", json={}, headers=headers).status_code == 404


def test_token_bound_to_person(catalog_client: TestClient) -> None:
    client = catalog_client
    anna = create_person(client, "Anna")
    ben = create_person(client, "Ben")
    headers = {"Authorization": f"Bearer {_token(client, personId=anna['id'])}"}
    raw = TestClient(client.app, base_url=ORIGIN)
    item = {"code": "bp_systolic", "value": 120, "effective_at": "2026-12-01T10:00:00Z"}
    other = raw.post(
        "/api/v1/ingest/observations", json={"person_id": ben["id"], "observations": [item]}, headers=headers
    )
    assert other.status_code == 403 and other.json()["detail"]["code"] == "token_person_mismatch"
    ok = raw.post("/api/v1/ingest/observations", json={"observations": [item]}, headers=headers)
    assert ok.status_code == 200 and ok.json()["accepted"] == 1


def test_revoked_token(catalog_client: TestClient) -> None:
    client = catalog_client
    created = client.post("/api/v1/auth/tokens", json={"name": "x", "scopes": ["ingest"]}).json()
    client.delete(f"/api/v1/auth/tokens/{created['id']}")
    raw = TestClient(client.app, base_url=ORIGIN)
    response = raw.post("/api/v1/ingest/observations", json={}, headers={"Authorization": f"Bearer {created['token']}"})
    assert response.status_code == 401
