"""Entries CRUD, validation, person access, rules/status/bonus endpoints."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from app.modules.checkups.service import today_local
from tests.helpers import ORIGIN, PASSWORD, create_person, make_pdf, upload

BASE = "/api/v1/checkups"


@pytest.fixture
def repo_app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app(catalog_dir=REPO_ROOT / "catalog")


@pytest.fixture
def rclient(repo_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(repo_app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        response = client.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert response.status_code == 201, response.text
        yield client


def years_ago(years: int, today: date | None = None) -> date:
    today = today or today_local()
    return today.replace(year=today.year - years, day=min(today.day, 28))


def test_crud_with_free_title(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    body = {"personId": pid, "title": "Augenärztliche Kontrolle", "doneOn": "2024-05-17", "precision": "month"}
    created = admin_client.post(f"{BASE}/entries", json=body)
    assert created.status_code == 201, created.text
    entry = created.json()
    assert (entry["doneOn"], entry["precision"], entry["ruleId"]) == ("2024-05-01", "month", None)

    listed = admin_client.get(f"{BASE}/entries", params={"person_id": pid}).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == entry["id"]
    assert admin_client.get(f"{BASE}/entries/{entry['id']}").json()["title"] == "Augenärztliche Kontrolle"

    patched = admin_client.patch(f"{BASE}/entries/{entry['id']}", json={"precision": "year", "notes": "synthetisch"})
    assert patched.status_code == 200, patched.text
    assert (patched.json()["doneOn"], patched.json()["notes"]) == ("2024-01-01", "synthetisch")
    cleared = admin_client.patch(f"{BASE}/entries/{entry['id']}", json={"title": "  "})
    assert cleared.status_code == 400 and cleared.json()["detail"]["code"] == "title_required"
    assert admin_client.patch(f"{BASE}/entries/{entry['id']}", json={"doneOn": None}).status_code == 400

    assert admin_client.delete(f"{BASE}/entries/{entry['id']}").status_code == 204
    assert admin_client.get(f"{BASE}/entries/{entry['id']}").status_code == 404


def test_validation_errors(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    today = today_local()
    missing = admin_client.post(f"{BASE}/entries", json={"personId": pid, "doneOn": "2024-01-01"})
    assert missing.status_code == 422
    unknown = admin_client.post(f"{BASE}/entries", json={"personId": pid, "ruleId": "nope", "doneOn": "2024-01-01"})
    assert unknown.status_code == 400 and unknown.json()["detail"]["code"] == "unknown_rule"
    future = (today + timedelta(days=5)).isoformat()
    response = admin_client.post(f"{BASE}/entries", json={"personId": pid, "title": "x", "doneOn": future})
    assert response.json()["detail"]["code"] == "date_in_future"
    response = admin_client.post(
        f"{BASE}/entries", json={"personId": pid, "title": "x", "doneOn": "2024-01-01", "providerId": "0" * 32}
    )
    assert response.json()["detail"]["code"] == "unknown_provider"
    response = admin_client.post(
        f"{BASE}/entries", json={"personId": pid, "title": "x", "doneOn": "2024-01-01", "documentId": "0" * 32}
    )
    assert response.json()["detail"]["code"] == "unknown_document"


def test_provider_and_document_links(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    provider = admin_client.post("/api/v1/providers", json={"name": "Praxis Synthetisch", "kind": "praxis"}).json()
    document = upload(admin_client, pid, make_pdf(), kind="letter")["document"]
    body = {
        "personId": pid,
        "title": "Kontrolle",
        "doneOn": "2025-02-03",
        "providerId": provider["id"],
        "documentId": document["id"],
        "providerName": "Dr. Beispiel",
    }
    created = admin_client.post(f"{BASE}/entries", json=body)
    assert created.status_code == 201, created.text
    other = create_person(admin_client, "Ben Beispiel")
    foreign = admin_client.post(f"{BASE}/entries", json={**body, "personId": other["id"]})
    assert foreign.json()["detail"]["code"] == "unknown_document"  # document of another person
    assert admin_client.delete(f"/api/v1/providers/{provider['id']}").status_code == 204
    assert admin_client.get(f"{BASE}/entries/{created.json()['id']}").json()["providerId"] is None


def test_member_without_grant_is_blocked(
    admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable[[str, str], None]
) -> None:
    pid = person["id"]
    entry = admin_client.post(f"{BASE}/entries", json={"personId": pid, "title": "x", "doneOn": "2024-01-01"}).json()
    for path in ("/entries", "/status", "/bonus"):
        response = member_client.get(f"{BASE}{path}", params={"person_id": pid})
        assert response.status_code == 403, path
        assert response.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"{BASE}/entries/{entry['id']}").status_code == 403
    assert member_client.delete(f"{BASE}/entries/{entry['id']}").status_code == 403
    body = {"personId": pid, "title": "y", "doneOn": "2024-01-01"}
    assert member_client.post(f"{BASE}/entries", json=body).status_code == 403

    grant(pid, "read")
    assert member_client.get(f"{BASE}/entries", params={"person_id": pid}).json()["total"] == 1
    assert member_client.get(f"{BASE}/status", params={"person_id": pid}).status_code == 200
    assert member_client.post(f"{BASE}/entries", json=body).status_code == 403
    assert member_client.patch(f"{BASE}/entries/{entry['id']}", json={"notes": "z"}).status_code == 403


def test_empty_catalog_is_harmless(admin_client: TestClient, person: dict) -> None:
    assert admin_client.get(f"{BASE}/rules").json() == {"items": [], "total": 0}
    status = admin_client.get(f"{BASE}/status", params={"person_id": person["id"]}).json()
    assert status["items"] == [] and status["birthDateMissing"] is True
    bonus = admin_client.get(f"{BASE}/bonus", params={"person_id": person["id"]}).json()
    assert bonus["available"] is False and bonus["years"] == []


def test_rules_endpoint(rclient: TestClient) -> None:
    rules = {r["id"]: r for r in rclient.get(f"{BASE}/rules").json()["items"]}
    skin = rules["skin_cancer_35"]
    assert skin["authority"] == "G-BA" and skin["needsReview"] is False
    assert skin["interval"] == {"type": "calendar_year_gap", "years": None, "maxCount": None, "calendarYears": 2}
    assert skin["reviewBy"] == "2027-12-31" and skin["validFrom"] == "2026-01-01" and skin["validUntil"] is None
    assert skin["sourceUrl"].startswith("https://www.g-ba.de/")
    assert rules["colorectal_colonoscopy_50"]["needsReview"] is True
    assert rules["colorectal_colonoscopy_50"]["interval"]["maxCount"] == 2
    u4 = rules["u4"]
    assert u4["window"]["start"]["months"] == 2 and u4["tolerance"]["end"]["days"] == 15
    assert u4["window"]["label"]["de"] == "3.–4. Lebensmonat"
    assert rules["mammography_45_49"]["startUnknown"] is True


def test_status_for_an_adult(rclient: TestClient) -> None:
    today = today_local()
    person = create_person(rclient, "Mara Beispiel", birthDate=f"{today.year - 40}-02-10", sexForReference="female")
    pid = person["id"]
    last = years_ago(3, today)
    created = rclient.post(
        f"{BASE}/entries",
        json={"personId": pid, "ruleId": "skin_cancer_35", "doneOn": last.isoformat(), "precision": "month"},
    )
    assert created.status_code == 201, created.text
    status = rclient.get(f"{BASE}/status", params={"person_id": pid}).json()
    assert status["birthDateMissing"] is False and status["sexMissing"] is False
    items = {item["ruleId"]: item for item in status["items"]}
    skin = items["skin_cancer_35"]
    assert (skin["state"], skin["reasonCode"]) == ("due", "interval_elapsed")
    assert skin["nextDue"] == f"{last.year + 2}-01-01" and skin["nextDuePrecision"] == "month"
    assert skin["lastEntry"]["id"] == created.json()["id"] and skin["authority"] == "G-BA"
    assert items["checkup_35"]["state"] == "due" and items["checkup_35"]["reasonCode"] == "never_done"
    assert items["checkup_18_34"]["state"] == "not_applicable"
    assert items["mammography_45_49"]["reasonCode"] == "start_unknown"
    assert items["prostate_45"]["reasonCode"] == "sex_mismatch"
    assert items["u1"]["reasonCode"] == "window_passed"
    assert items["colorectal_ifobt_50"]["state"] == "not_yet"
    # due first, not applicable last
    states = [item["state"] for item in status["items"]]
    assert states[0] == "due" and states[-1] == "not_applicable"


def test_status_without_birth_date(rclient: TestClient) -> None:
    pid = create_person(rclient, "Ohne Datum")["id"]
    status = rclient.get(f"{BASE}/status", params={"person_id": pid}).json()
    assert status["birthDateMissing"] is True and status["sexMissing"] is True
    items = {item["ruleId"]: item for item in status["items"]}
    assert items["checkup_35"]["reasonCode"] == "birth_date_missing"
    assert items["u2"]["reasonCode"] == "birth_date_missing"
    assert items["mammography_50_75"]["reasonCode"] == "sex_missing"


def test_child_status(rclient: TestClient) -> None:
    today = today_local()
    birth = today - timedelta(days=100)  # U4 window: months 2-4 of age
    pid = create_person(rclient, "Kind Beispiel", birthDate=birth.isoformat(), sexForReference="male")["id"]
    for rule_id, days in (("u1", 0), ("u2", 4), ("u3", 25)):
        response = rclient.post(
            f"{BASE}/entries",
            json={"personId": pid, "ruleId": rule_id, "doneOn": (birth + timedelta(days=days)).isoformat()},
        )
        assert response.status_code == 201, response.text
    items = {i["ruleId"]: i for i in rclient.get(f"{BASE}/status", params={"person_id": pid}).json()["items"]}
    assert [items[r]["state"] for r in ("u1", "u2", "u3")] == ["done_once"] * 3
    assert items["u4"]["state"] == "due" and items["u4"]["reasonCode"] in ("window_open", "tolerance_open")
    assert items["u9"]["state"] == "not_yet"
    assert items["dental_adult"]["state"] == "not_yet"


def test_bonus_endpoint(rclient: TestClient) -> None:
    today = today_local()
    pid = create_person(rclient, "Jonas Beispiel", birthDate="1981-09-02", sexForReference="male")["id"]
    gap = today.year - 3
    for year in range(today.year - 6, today.year):
        if year == gap:
            continue
        body = {"personId": pid, "ruleId": "dental_adult", "doneOn": f"{year}-04-01"}
        assert rclient.post(f"{BASE}/entries", json=body).status_code == 201
    bonus = rclient.get(f"{BASE}/bonus", params={"person_id": pid}).json()
    assert bonus["available"] is True and bonus["ruleIds"] == ["dental_adult", "dental_child"]
    assert bonus["streakYears"] == 6 and bonus["toleratedGapYear"] == gap and bonus["percent"] == 70
    years = {y["year"]: y for y in bonus["years"]}
    assert years[gap]["status"] == "tolerated_gap" and years[today.year]["status"] == "open"
    assert bonus["exemptYears"] == [2020] and bonus["toleratedGaps"] == 1
    assert bonus["nextLevel"] == {"years": 10, "percent": 75} and bonus["yearsToNextLevel"] == 4
    assert any("[ungeprüft]" in note["de"] for note in bonus["unverifiedNotes"])
    assert {source["label"] for source in bonus["sources"]} >= {"§55 SGB V"}
