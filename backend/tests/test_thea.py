from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.plugins import Plugin
from tests.helpers import ORIGIN, PASSWORD, create_person, make_pdf, upload


class DummyThea:
    module = "dummy"
    seen: list[ResolvedTheaContext] = []  # noqa: RUF012

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        self.seen.append(ctx)
        ids = [e.id for e in ctx.entities]
        source = TheaSource(id="Q1", kind="entry", ref=TheaEntityRef(type="person", id=ctx.person_id or "-"))
        return [
            TheaStatement(
                id=statement_id("fakt", "dummy", ids, ctx.data_version),
                kind="fakt",
                text=f"{len(ids)} Einträge [Q1].",
                sources=[source],
            ),
            TheaStatement(id="no-source", kind="fakt", text="Ohne Quelle"),  # dropped: fakt needs sources
            TheaStatement(id="hint", kind="hinweis", text="Hinweis ohne Quelle ist erlaubt."),
        ]

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        return []


class BrokenThea:
    module = "dummy"

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        raise RuntimeError("boom")

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        return []


@pytest.fixture
def thea_client(make_app) -> Iterator[TestClient]:
    DummyThea.seen.clear()
    app = make_app(extra_plugins=[Plugin(name="dummy", thea_providers=[DummyThea(), BrokenThea()])])
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        yield client


def test_statements_from_registered_provider(thea_client: TestClient) -> None:
    anna = create_person(thea_client, "Anna")
    ben = create_person(thea_client, "Ben")
    doc_anna = upload(thea_client, anna["id"], make_pdf())["document"]
    doc_ben = upload(thea_client, ben["id"], make_pdf([["anderer Inhalt"]]))["document"]
    ctx = {
        "module": "dummy",
        "screen": "list",
        "personId": anna["id"],
        "entities": [
            {"type": "document", "id": doc_anna["id"]},
            {"type": "document", "id": doc_ben["id"]},  # other person -> dropped (isolation)
            {"type": "document", "id": "missing"},  # unknown -> dropped
            {"type": "unknown_type", "id": "x"},
        ],
        "range": {"from": "2013-01-01", "to": "2026-12-03"},
        "viewText": "Dummy › Liste",
    }
    response = thea_client.post("/api/v1/thea/statements", json=ctx)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ai"] == {"state": "off", "jobId": None}
    assert isinstance(data["dataVersion"], int)
    texts = [s["text"] for s in data["statements"]]
    assert texts == ["1 Einträge [Q1].", "Hinweis ohne Quelle ist erlaubt."]
    assert data["statements"][0]["origin"] == "regel" and data["statements"][0]["module"] == "dummy"
    resolved = DummyThea.seen[-1]
    assert [e.id for e in resolved.entities] == [doc_anna["id"]]
    assert resolved.ctx.range is not None and str(resolved.ctx.range.from_) == "2013-01-01"


def test_fingerprint_is_stable() -> None:
    assert statement_id("fakt", "labs", ["b", "a"], 3) == statement_id("fakt", "labs", ["a", "b"], 3)
    assert statement_id("fakt", "labs", ["a"], 3) != statement_id("fakt", "labs", ["a"], 4)


def test_family_context_has_no_person_entities(thea_client: TestClient) -> None:
    anna = create_person(thea_client, "Anna")
    doc = upload(thea_client, anna["id"], make_pdf())["document"]
    ctx = {"module": "dummy", "screen": "home", "entities": [{"type": "document", "id": doc["id"]}]}
    thea_client.post("/api/v1/thea/statements", json=ctx)
    assert DummyThea.seen[-1].entities == [] and DummyThea.seen[-1].person is None


def test_member_cannot_query_foreign_person(admin_client: TestClient, member_client: TestClient) -> None:
    anna = create_person(admin_client, "Anna")
    response = member_client.post(
        "/api/v1/thea/statements", json={"module": "home", "screen": "home", "personId": anna["id"]}
    )
    assert response.status_code == 403


def test_home_counters_and_status(admin_client: TestClient, person: dict) -> None:
    payload = {"module": "home", "screen": "home"}
    assert admin_client.post("/api/v1/thea/statements", json=payload).json()["statements"] == []
    status = admin_client.get("/api/v1/thea/status").json()
    assert status["ai"] == "aus" and status["localOnly"] == {"global": True, "person": False}
