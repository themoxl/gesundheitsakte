"""Helpers for the labs tests (synthetic data only)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def add_entry(
    client: TestClient, person_id: str, day: str, items: list[tuple], lab: str = "Labor Beispielstadt"
) -> dict:
    """items: (code, value, unit|None, reference|None)."""
    body = {
        "personId": person_id,
        "collectedOn": day,
        "labName": lab,
        "items": [
            {"code": code, "value": value, "unit": unit, "reference": reference}
            for code, value, unit, reference in items
        ],
    }
    response = client.post("/api/v1/labs/entries", json=body)
    assert response.status_code == 201, response.text
    return response.json()
