"""Helpers shared by the vitals tests."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from tests.helpers import ORIGIN


def ingest_token(
    client: TestClient, name: str = "Sync", person_id: str | None = None, scopes: list[str] | None = None
) -> str:
    body: dict[str, object] = {"name": name, "scopes": scopes or ["ingest"]}
    if person_id:
        body["personId"] = person_id
    response = client.post("/api/v1/auth/tokens", json=body)
    assert response.status_code == 201, response.text
    return response.json()["token"]


def raw_client(client: TestClient) -> TestClient:
    """Client without cookies and Origin - like Home Assistant or a phone app."""
    return TestClient(client.app, base_url=ORIGIN)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
