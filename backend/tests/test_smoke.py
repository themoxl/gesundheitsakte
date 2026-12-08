from __future__ import annotations

from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_setup_flow(admin_client: TestClient, person: dict) -> None:
    me = admin_client.get("/api/v1/auth/me").json()
    assert me["role"] == "admin"
    assert person["slug"] == "anna-beispiel"
