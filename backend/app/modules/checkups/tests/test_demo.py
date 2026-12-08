"""``seed_demo`` on a fresh database: fictional family, no commit, tolerant of missing keys."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import REPO_ROOT
from app.modules.checkups.demo import seed_demo
from app.modules.checkups.models import CheckupEntry
from tests.helpers import ORIGIN, PASSWORD, create_person

TODAY = date(2026, 12, 3)


@pytest.fixture
def repo_app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def rclient(repo_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(repo_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


def family(client: TestClient) -> dict[str, str]:
    data = {
        "mara": ("Mara Beispiel", "1984-05-14", "female"),
        "jonas": ("Jonas Beispiel", "1981-09-02", "male"),
        "lina": ("Lina Beispiel", "2016-03-21", "female"),
        "paul": ("Paul Beispiel", "2023-11-08", "male"),
    }
    return {
        key: create_person(client, name, birthDate=birth, sexForReference=sex)["id"]
        for key, (name, birth, sex) in data.items()
    }


def count(session, person_id: str | None = None) -> int:
    query = select(func.count()).select_from(CheckupEntry)
    if person_id:
        query = query.where(CheckupEntry.person_id == person_id)
    return session.scalar(query) or 0


def test_seed_demo_on_fresh_db(rclient: TestClient, repo_app: FastAPI) -> None:
    persons = family(rclient)
    with repo_app.state.db.session() as session:
        seed_demo(session, persons, TODAY)
        session.rollback()  # seed_demo must not commit
        assert count(session) == 0
        seed_demo(session, persons, TODAY)
        session.commit()
        assert all(count(session, pid) > 0 for pid in persons.values())

    lina = {
        i["ruleId"]: i
        for i in rclient.get("/api/v1/checkups/status", params={"person_id": persons["lina"]}).json()["items"]
    }
    assert all(lina[f"u{n}"]["state"] == "done_once" for n in range(1, 10))
    assert lina["j1"]["state"] == "not_yet"
    paul = {
        i["ruleId"]: i
        for i in rclient.get("/api/v1/checkups/status", params={"person_id": persons["paul"]}).json()["items"]
    }
    assert paul["u7"]["state"] == "done_once"
    jonas = rclient.get("/api/v1/checkups/status", params={"person_id": persons["jonas"]}).json()["items"]
    assert any(i["ruleId"] == "checkup_35" and i["lastEntry"] is not None for i in jonas)

    bonus = rclient.get("/api/v1/checkups/bonus", params={"person_id": persons["mara"]}).json()
    assert bonus["toleratedGapYear"] is not None and bonus["streakYears"] >= 5

    statements = rclient.post(
        "/api/v1/thea/statements", json={"module": "checkups", "screen": "list", "personId": persons["mara"]}
    ).json()["statements"]
    assert any(s["kind"] == "erinnerung" for s in statements)


def test_seed_demo_tolerates_missing_keys_and_birth_dates(rclient: TestClient, repo_app: FastAPI) -> None:
    lonely = create_person(rclient, "Paul ohne Datum")["id"]  # falls back to the demo birth date
    with repo_app.state.db.session() as session:
        seed_demo(session, {}, TODAY)
        assert count(session) == 0
        seed_demo(session, {"paul": lonely, "unknown": "0" * 32}, TODAY)
        session.flush()
        assert count(session, lonely) > 0
        session.rollback()
