"""Emergency module: profile CRUD incl. person fields, access, summary, Thea, export, search, demo.
Synthetic data only."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.emergency.demo import seed_demo
from app.modules.emergency.models import EmergencyProfile
from tests.helpers import create_person

FULL = {
    "bloodGroup": "A Rh+",
    "bloodGroupSource": "Blutspendeausweis (synthetisch)",
    "emergencyContacts": [{"name": "Kontakt Synthetisch", "relation": "Partner", "phone": "0000 111"}],
    "organDonation": "yes_except",
    "organDonationDetail": "ausgenommen Testorgan",
    "organDonationLocation": "Ausweis im Portemonnaie",
    "implants": [
        {
            "name": "Synthetisches Implantat",
            "bodySite": "linkes Knie",
            "implantedOn": "03.2020",
            "passport": True,
            "mriInfo": "laut Pass bedingt MRT-tauglich",
        }
    ],
    "directives": "Ordner im Schrank (synthetisch)",
    "notes": "Synthetischer Hinweis",
}


def _url(person: dict) -> str:
    return f"/api/v1/emergency/profiles/{person['id']}"


def test_empty_profile_and_full_put(admin_client: TestClient, person: dict) -> None:
    empty = admin_client.get(_url(person))
    assert empty.status_code == 200, empty.text
    data = empty.json()
    assert data["exists"] is False and data["id"] is None and data["implants"] == []
    assert data["bloodGroup"] is None and data["emergencyContacts"] == [] and data["updatedAt"] is None

    saved = admin_client.put(_url(person), json=FULL)
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["exists"] is True and data["organDonation"] == "yes_except"
    assert data["implants"][0]["implantedOn"] == "2020-03" and data["implants"][0]["passport"] is True
    assert data["bloodGroup"] == "A Rh+" and data["emergencyContacts"][0]["name"] == "Kontakt Synthetisch"

    # blood group + contacts live in the person row (single source for the persons page and summaries)
    stored = admin_client.get(f"/api/v1/persons/{person['id']}").json()
    assert stored["bloodGroup"] == "A Rh+"
    assert stored["emergencyContacts"][0]["phone"] == "0000 111"


def test_partial_put_and_validation(admin_client: TestClient, person: dict) -> None:
    admin_client.put(_url(person), json=FULL)
    partial = admin_client.put(_url(person), json={"notes": "  Neuer Hinweis  ", "organDonationDetail": None})
    assert partial.status_code == 200, partial.text
    data = partial.json()
    assert data["notes"] == "Neuer Hinweis" and data["organDonationDetail"] is None
    assert data["bloodGroup"] == "A Rh+" and len(data["implants"]) == 1 and data["directives"]

    cleared = admin_client.put(_url(person), json={"implants": [], "bloodGroup": "", "emergencyContacts": []}).json()
    assert cleared["implants"] == [] and cleared["bloodGroup"] is None and cleared["emergencyContacts"] == []

    assert admin_client.put(_url(person), json={"organDonation": "vielleicht"}).status_code == 422
    bad_date = {"implants": [{"name": "X", "implantedOn": "2020-13"}]}
    assert admin_client.put(_url(person), json=bad_date).status_code == 422
    assert admin_client.put(_url(person), json={"implants": [{"name": ""}]}).status_code == 422
    assert admin_client.put(_url(person), json={"bloodGroup": "x" * 17}).status_code == 422
    assert admin_client.get("/api/v1/emergency/profiles/" + "0" * 32).status_code == 404


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    denied = member_client.get(_url(person))
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "person_access_denied"
    grant(person["id"], "read")
    assert member_client.get(_url(person)).status_code == 200
    assert member_client.put(_url(person), json={"notes": "x"}).status_code == 403
    grant(person["id"], "write")
    assert member_client.put(_url(person), json={"notes": "x"}).status_code == 200


def test_summary_sections(admin_client: TestClient, person: dict) -> None:
    summary = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "emergency_profile" for s in summary["sections"])  # empty profile -> no section
    admin_client.put(_url(person), json=FULL)

    summary = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    keys = [s["key"] for s in summary["sections"]]
    assert keys[:3] == ["person", "emergency_contacts", "emergency_profile"]  # persons core stays first
    section = next(s for s in summary["sections"] if s["key"] == "emergency_profile")
    assert section["module"] == "emergency" and section["titleKey"] == "emergency:summary.profile"
    labels = [i["label"] for i in section["items"]]
    assert labels[0] == "Organspende" and "Synthetisches Implantat" in labels
    organ = section["items"][0]
    assert organ["value"] == "Ja, mit Ausnahmen" and "Ausweis im Portemonnaie" in organ["detail"]
    implant = next(i for i in section["items"] if i["label"] == "Synthetisches Implantat")
    assert implant["value"] == "linkes Knie" and "Implantatpass vorhanden" in implant["detail"]
    assert implant["sourceRef"]["type"] == "emergency_profile"
    assert any(i["label"] == "Blutgruppe – Nachweis" for i in section["items"])
    blood = next(s for s in summary["sections"] if s["key"] == "person")
    assert any(i["value"] == "A Rh+" for i in blood["items"])

    visit = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    implants = next(s for s in visit["sections"] if s["key"] == "implants")
    assert [i["label"] for i in implants["items"]] == ["Synthetisches Implantat"]
    assert not any(s["key"] == "emergency_profile" for s in visit["sections"])


def test_thea_completeness_hints(admin_client: TestClient, person: dict) -> None:
    ctx = {"module": "emergency", "screen": "overview", "personId": person["id"]}
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    texts = {s["text"] for s in statements}
    assert texts == {"Blutgruppe fehlt.", "Kein Notfallkontakt.", "Keine Angabe zur Organspende."}
    assert all(s["kind"] == "hinweis" and s["module"] == "emergency" for s in statements)

    admin_client.put(_url(person), json={"bloodGroup": "0 Rh-"})
    texts = {s["text"] for s in admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]}
    assert texts == {"Kein Notfallkontakt.", "Keine Angabe zur Organspende."}

    admin_client.put(_url(person), json=FULL)
    assert admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"] == []

    admin_client.put(_url(person), json={"bloodGroup": None})
    printed = admin_client.post("/api/v1/thea/statements", json={**ctx, "screen": "print"}).json()
    assert printed["statements"] == []  # nothing in the print view


def test_export_search_and_notes(admin_client: TestClient, person: dict) -> None:
    profile = admin_client.put(_url(person), json=FULL).json()
    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    rows = export["modules"]["emergency"]["emergency_profile"]
    assert len(rows) == 1 and rows[0]["implants"][0]["name"] == "Synthetisches Implantat"

    hits = admin_client.get("/api/v1/search", params={"q": "synthetisches impl"}).json()["items"]
    assert any(h["type"] == "emergency_profile" and h["url"] == "/emergency" for h in hits)
    assert not any(
        h["type"] == "emergency_profile"
        for h in admin_client.get("/api/v1/search", params={"q": "zzqq"}).json()["items"]
    )

    note = admin_client.post(
        "/api/v1/notes", json={"targetType": "emergency_profile", "targetId": profile["id"], "text": "x"}
    )
    assert note.status_code == 201 and note.json()["personId"] == person["id"]


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    persons = {key: create_person(admin_client, f"Demo {key}")["id"] for key in ("mara", "jonas", "lina", "paul")}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        assert session.query(EmergencyProfile).count() == 4
        seed_demo(session, persons, datetime.date(2026, 12, 3))  # tolerant to a second call
        session.commit()
        assert session.query(EmergencyProfile).count() == 4
    summary = admin_client.get(f"/api/v1/summary/{persons['jonas']}", params={"purpose": "emergency"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "emergency_profile")
    assert any("Kreuzband" in i["label"] for i in section["items"])
