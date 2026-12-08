"""Module contracts: entity type, timeline, Thea (statements + facts), reminders, export, search, summary."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import REPO_ROOT
from app.core.auth.models import User
from app.core.persons.models import Person
from app.core.thea.contract import ResolvedTheaContext, TheaContext
from app.modules.checkups.providers import CheckupThea
from app.modules.checkups.service import today_local
from tests.helpers import ORIGIN, PASSWORD, create_person

BASE = "/api/v1/checkups"


@pytest.fixture
def repo_app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def rclient(repo_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(repo_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code == 201
        yield client


@pytest.fixture
def scenario(rclient: TestClient) -> dict:
    """Synthetic adult: skin cancer screening 3 years ago (month precision), dental years with one gap."""
    today = today_local()
    person = create_person(rclient, "Mara Beispiel", birthDate=f"{today.year - 42}-05-14", sexForReference="female")
    pid = person["id"]
    last_year = today.year - 3
    skin = rclient.post(
        f"{BASE}/entries",
        json={
            "personId": pid,
            "ruleId": "skin_cancer_35",
            "doneOn": f"{last_year}-05-20",
            "precision": "month",
            "providerName": "Hautarztpraxis Synthetisch",
        },
    ).json()
    for year in range(today.year - 7, today.year):
        if year != today.year - 2:
            rclient.post(f"{BASE}/entries", json={"personId": pid, "ruleId": "dental_adult", "doneOn": f"{year}-03-03"})
    return {"pid": pid, "skin": skin, "last_year": last_year, "today": today}


def test_timeline_export_search_notes(rclient: TestClient, scenario: dict) -> None:
    pid, skin = scenario["pid"], scenario["skin"]
    timeline = rclient.get("/api/v1/timeline", params={"person_id": pid}).json()["items"]
    event = next(e for e in timeline if e["id"] == f"checkups:checkup_entry:{skin['id']}")
    assert event["title"] == "Hautkrebs-Screening" and event["url"] == f"/checkups?entry={skin['id']}"
    assert event["precision"] == "date" and event["ref"]["type"] == "checkup_entry"
    assert event["summary"] == f"05/{scenario['last_year']} · Hautarztpraxis Synthetisch"

    export = rclient.get("/api/v1/export", params={"person_id": pid}).json()
    assert len(export["modules"]["checkups"]["checkups_entry"]) == 7

    hits = rclient.get("/api/v1/search", params={"q": "Hautkrebs"}).json()["items"]
    assert any(h["id"] == skin["id"] and h["type"] == "checkup_entry" for h in hits)
    by_provider = rclient.get("/api/v1/search", params={"q": "Synthetisch"}).json()["items"]
    assert any(h["id"] == skin["id"] for h in by_provider)

    note = rclient.post("/api/v1/notes", json={"targetType": "checkup_entry", "targetId": skin["id"], "text": "x"})
    assert note.status_code == 201, note.text
    assert note.json()["personId"] == pid


def test_thea_statements(rclient: TestClient, scenario: dict) -> None:
    pid, skin, last_year = scenario["pid"], scenario["skin"], scenario["last_year"]
    ctx = {"module": "checkups", "screen": "list", "personId": pid}
    response = rclient.post("/api/v1/thea/statements", json=ctx)
    assert response.status_code == 200, response.text
    statements = response.json()["statements"]
    skin_statement = next(s for s in statements if s["target"] and s["target"]["id"] == skin["id"])
    assert skin_statement["kind"] == "erinnerung" and skin_statement["tone"] == "beachten"
    assert skin_statement["text"] == (
        f"Hautkrebs-Screening zuletzt 05/{last_year} [Q2], laut Katalog fällig seit 01/{last_year + 2} (G-BA) [Q1]."
    )
    kinds = {source["kind"] for source in skin_statement["sources"]}
    assert kinds == {"catalog_rule", "entry"}
    rule_source = next(s for s in skin_statement["sources"] if s["kind"] == "catalog_rule")
    assert rule_source["ref"] == {
        "type": "checkup_rule",
        "id": "skin_cancer_35",
        "label": "Hautkrebs-Screening (G-BA)",
        "url": "/checkups?rule=skin_cancer_35",  # entity type checkup_rule (catalog rule, not person-owned)
    }
    bonus = next(s for s in statements if s["text"].startswith("Zahn-Bonusheft"))
    gap = scenario["today"].year - 2
    assert bonus["text"] == f"Zahn-Bonusheft: 7 Jahre lückenlos, Lücke {gap} toleriert [Q1]."
    assert bonus["sources"][0]["kind"] == "derived"
    assert all(len(s["text"]) <= 200 for s in statements)
    assert not any("empfehl" in s["text"].lower() for s in statements)

    selected = {**ctx, "screen": "detail", "selection": {"type": "checkup_entry", "id": skin["id"], "label": "x"}}
    first = rclient.post("/api/v1/thea/statements", json=selected).json()["statements"][0]
    assert first["kind"] == "fakt" and first["text"] == f"Hautkrebs-Screening erfasst für 05/{last_year} [Q1]."

    family = rclient.post("/api/v1/thea/statements", json={"module": "checkups", "screen": "list"}).json()
    assert family["statements"] == []


def test_thea_birth_date_missing_and_facts(rclient: TestClient, repo_app: FastAPI, scenario: dict) -> None:
    pid = create_person(rclient, "Ohne Datum")["id"]
    statements = rclient.post(
        "/api/v1/thea/statements", json={"module": "checkups", "screen": "list", "personId": pid}
    ).json()["statements"]
    assert [s["kind"] for s in statements] == ["hinweis"]
    assert statements[0]["text"].startswith("Geburtsdatum fehlt")

    with repo_app.state.db.session() as session:
        user = session.scalars(select(User)).first()
        person = session.get(Person, scenario["pid"])
        assert user is not None and person is not None
        ctx = ResolvedTheaContext(
            ctx=TheaContext(module="checkups", screen="list", person_id=person.id),
            user=user,
            person=person,
            person_ids=[person.id],
            data_version=person.data_version,
        )
        facts = CheckupThea().facts(ctx, session)
    labels = {fact.label: fact for fact in facts}
    assert labels["Hautkrebs-Screening"].value.startswith("laut Katalog fällig seit 01/")
    assert labels["Hautkrebs-Screening"].source.kind == "catalog_rule"
    assert labels["Zahn-Bonusheft"].value == "7"
    assert [fact.id for fact in facts] == [f"Q{i}" for i in range(1, len(facts) + 1)]


def test_reminders_are_idempotent(rclient: TestClient, scenario: dict) -> None:
    pid, last_year = scenario["pid"], scenario["last_year"]
    first = rclient.post("/api/v1/reminders/sync", params={"person_id": pid})
    assert first.status_code == 200, first.text
    assert first.json()["created"] >= 1
    assert rclient.post("/api/v1/reminders/sync", params={"person_id": pid}).json()["created"] == 0
    reminders = rclient.get("/api/v1/reminders", params={"person_id": pid}).json()["items"]
    keys = {r["key"]: r for r in reminders if r["sourceModule"] == "checkups"}
    skin_key = f"checkups:skin_cancer_35:{last_year + 2}-01-01"
    assert skin_key in keys and keys[skin_key]["title"] == "Hautkrebs-Screening"
    assert "G-BA" in (keys[skin_key]["details"] or "")
    # recording the screening moves the due date -> the old reminder is dismissed, no new one yet
    today = scenario["today"]
    rclient.post(f"{BASE}/entries", json={"personId": pid, "ruleId": "skin_cancer_35", "doneOn": today.isoformat()})
    rclient.post("/api/v1/reminders/sync", params={"person_id": pid})
    after = {r["key"]: r for r in rclient.get("/api/v1/reminders", params={"person_id": pid}).json()["items"]}
    assert after[skin_key]["status"] == "dismissed"
    assert not any(k.startswith("checkups:skin_cancer_35:") and v["status"] == "open" for k, v in after.items())


def test_summary_doctor_visit_only(rclient: TestClient, scenario: dict) -> None:
    pid = scenario["pid"]
    summary = rclient.get(f"/api/v1/summary/{pid}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "checkups")
    assert section["titleKey"] == "checkups:summary.title" and section["order"] == 60
    items = {item["label"]: item for item in section["items"]}
    skin = items["Hautkrebs-Screening"]
    assert skin["value"].startswith("laut Katalog fällig seit") and skin["tone"] == "beachten"
    assert skin["sourceRef"]["id"] == scenario["skin"]["id"]
    assert items["Zahn-Bonusheft"]["value"] == "7 Jahre lückenlos"
    emergency = rclient.get(f"/api/v1/summary/{pid}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "checkups" for s in emergency["sections"])
