"""Small helpers shared by the imaging tests."""

from __future__ import annotations

import numpy as np
from fastapi.testclient import TestClient


def series_by_name(detail: dict, name: str) -> dict:
    return next(s for s in detail["series"] if s["description"] == name)


def get_frame(client: TestClient, series_id: str, index: int) -> tuple[np.ndarray, dict[str, str]]:
    response = client.get(f"/api/v1/imaging/series/{series_id}/frames/{index}")
    assert response.status_code == 200, response.text
    headers = {k.lower(): v for k, v in response.headers.items()}
    values = np.frombuffer(response.content, dtype="<f4").reshape(int(headers["x-height"]), int(headers["x-width"]))
    return values, headers
