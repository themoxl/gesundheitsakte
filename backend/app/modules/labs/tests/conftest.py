"""Fixtures for the labs tests: an app with the REAL repo catalog (catalog/observations + catalog/derived).

All data is synthetic (fictional persons, made-up values)."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from tests.helpers import ORIGIN, PASSWORD, create_person, login


@pytest.fixture
def labs_app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def labs_client(labs_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(labs_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert response.status_code == 201, response.text
        yield client


@pytest.fixture
def labs_person(labs_client: TestClient) -> dict:
    return create_person(labs_client, "Mara Beispiel")


@pytest.fixture
def labs_member(labs_client: TestClient, labs_app: FastAPI) -> Iterator[TestClient]:
    response = labs_client.post(
        "/api/v1/auth/users", json={"username": "mitglied", "password": PASSWORD, "role": "member"}
    )
    assert response.status_code == 201, response.text
    member = TestClient(labs_app, base_url=ORIGIN, headers={"Origin": ORIGIN})
    login(member, "mitglied")
    yield member
    member.close()


@pytest.fixture
def labs_grant(labs_client: TestClient) -> Callable[[str, str], None]:
    def _grant(person_id: str, level: str = "read") -> None:
        users = labs_client.get("/api/v1/auth/users").json()["items"]
        member = next(u for u in users if u["username"] == "mitglied")
        access = [*member["personAccess"], {"personId": person_id, "level": level}]
        response = labs_client.put(f"/api/v1/auth/users/{member['id']}/access", json=access)
        assert response.status_code == 200, response.text

    return _grant
