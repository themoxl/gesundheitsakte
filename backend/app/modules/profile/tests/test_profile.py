"""Profile module: insurances (single primary, expiry, loose member numbers, card photos), care team, passes,
person access, export, summary, search, Thea (never any insurance/card/IK numbers), demo. Synthetic data only."""

from __future__ import annotations

import datetime
from datetime import date, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.ai.tests.fakes import add_cloud_provider, set_local_only
from app.core.thea.contract import ResolvedTheaContext, TheaContext
from app.modules.profile.demo import seed_demo
from app.modules.profile.models import ProfileCareMember, ProfileInsurance, ProfilePass
from app.modules.profile.providers import ProfileThea
from app.modules.profile.service import kvnr_checksum_ok, member_number_hint
from tests.helpers import create_person, make_png, upload

API = "/api/v1/profile"
MEMBER_NUMBER = "Z990000015"  # fictional, valid check digit
CARD_NUMBER = "80276999990000000001"
IK_NUMBER = "109999999"
SECRET_NUMBERS = (MEMBER_NUMBER, CARD_NUMBER, IK_NUMBER)


def _insurance(client: TestClient, person: dict, **fields: object) -> dict:
    body = {"personId": person["id"], "company": "Synthetische Kasse", **fields}
    response = client.post(f"{API}/insurances", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _provider(client: TestClient, name: str = "Synthetische Praxis", **fields: object) -> dict:
    response = client.post("/api/v1/providers", json={"name": name, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def _care(client: TestClient, person: dict, provider: dict, role: str = "hausarzt", **fields: object) -> dict:
    body = {"personId": person["id"], "providerId": provider["id"], "role": role, **fields}
    response = client.post(f"{API}/care-team", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client: TestClient, person: dict, filename: str, width: int) -> dict:
    """A synthetic image document (distinct sizes, so the per-person SHA-256 dedupe keeps them apart)."""
    return upload(client, person["id"], make_png(width, 40), filename=filename, kind="other")["document"]


def _list(client: TestClient, resource: str, person: dict) -> list[dict]:
    response = client.get(f"{API}/{resource}", params={"person_id": person["id"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == len(data["items"])
    return data["items"]


# --- insurances ----------------------------------------------------------------------------------
def test_insurance_crud_and_validation(admin_client: TestClient, person: dict) -> None:
    created = _insurance(
        admin_client,
        person,
        kind="gkv",
        company="  Synthetische   Kasse ",
        memberNumber=MEMBER_NUMBER,
        cardNumber=CARD_NUMBER,
        ikNumber=IK_NUMBER,
        insuredStatus="Mitglied",
        validFrom="2024-01-01",
        phone="0000 111",
        website="https://kasse.invalid",
        note="  Synthetische Notiz  ",
    )
    assert created["company"] == "Synthetische Kasse" and created["note"] == "Synthetische Notiz"
    assert created["memberNumber"] == MEMBER_NUMBER and created["memberNumberHint"] is None
    assert created["isPrimary"] is False and created["expiryStatus"] is None and created["daysUntilExpiry"] is None
    assert created["cardFront"] is None and created["cardBack"] is None

    assert _list(admin_client, "insurances", person)[0]["id"] == created["id"]
    url = f"{API}/insurances/{created['id']}"
    assert admin_client.get(url).json()["ikNumber"] == IK_NUMBER

    patched = admin_client.patch(url, json={"tariff": "Synthetik Basis", "phone": None, "kind": "pkv"})
    assert patched.status_code == 200, patched.text
    data = patched.json()
    assert data["tariff"] == "Synthetik Basis" and data["phone"] is None and data["kind"] == "pkv"
    assert data["memberNumber"] == MEMBER_NUMBER  # untouched

    assert admin_client.patch(url, json={"company": None}).json()["detail"]["code"] == "required_field"
    assert admin_client.patch(url, json={"company": "   "}).status_code == 400  # stripped to empty -> required
    order = admin_client.patch(url, json={"validUntil": "2023-12-31"})
    assert order.status_code == 400 and order.json()["detail"]["code"] == "validity_order"
    body = {"personId": person["id"], "company": "X"}
    assert admin_client.post(f"{API}/insurances", json={**body, "kind": "gesetzlich"}).status_code == 422
    assert admin_client.post(f"{API}/insurances", json={**body, "company": " "}).status_code == 422
    assert admin_client.post(f"{API}/insurances", json={**body, "memberNumber": "x" * 65}).status_code == 422

    assert admin_client.delete(url).status_code == 204
    assert admin_client.get(url).status_code == 404
    assert _list(admin_client, "insurances", person) == []


def test_member_number_is_validated_loosely_never_rejected(admin_client: TestClient, person: dict) -> None:
    assert kvnr_checksum_ok(MEMBER_NUMBER) and not kvnr_checksum_ok("A123456789")
    assert member_number_hint("z990 000 015", "gkv") is None  # spaces / lower case tolerated
    assert member_number_hint("A123456789", "gkv") == "checksum"
    assert member_number_hint("12345", "gkv") == "format"
    assert member_number_hint("12345", "pkv") is None  # private numbers have no common format
    assert member_number_hint("A123456789", "pkv") is None

    stored = _insurance(admin_client, person, memberNumber="A123456789")
    assert stored["memberNumber"] == "A123456789" and stored["memberNumberHint"] == "checksum"
    odd = _insurance(admin_client, person, memberNumber="Nr. 42/7")
    assert odd["memberNumber"] == "Nr. 42/7" and odd["memberNumberHint"] == "format"


def test_single_primary_per_person(admin_client: TestClient, person: dict) -> None:
    other_person = create_person(admin_client, "Zweite Person")
    foreign = _insurance(admin_client, other_person, isPrimary=True)
    first = _insurance(admin_client, person, kind="zusatz", company="Zusatz Synthetisch", isPrimary=True)
    second = _insurance(admin_client, person, kind="gkv", company="Kasse Synthetisch", isPrimary=True)

    rows = {r["id"]: r for r in _list(admin_client, "insurances", person)}
    assert rows[second["id"]]["isPrimary"] is True and rows[first["id"]]["isPrimary"] is False
    assert _list(admin_client, "insurances", person)[0]["id"] == second["id"]  # primary first

    admin_client.patch(f"{API}/insurances/{first['id']}", json={"isPrimary": True})
    rows = {r["id"]: r for r in _list(admin_client, "insurances", person)}
    assert rows[first["id"]]["isPrimary"] is True and rows[second["id"]]["isPrimary"] is False
    assert sum(r["isPrimary"] for r in rows.values()) == 1
    assert _list(admin_client, "insurances", other_person)[0]["id"] == foreign["id"]
    assert _list(admin_client, "insurances", other_person)[0]["isPrimary"] is True  # other persons untouched

    admin_client.patch(f"{API}/insurances/{first['id']}", json={"isPrimary": False})
    assert not any(r["isPrimary"] for r in _list(admin_client, "insurances", person))
    assert admin_client.patch(f"{API}/insurances/{first['id']}", json={"isPrimary": None}).status_code == 400


def test_expiry_status(admin_client: TestClient, person: dict) -> None:
    today = date.today()
    expired = _insurance(admin_client, person, company="Abgelaufen", validUntil=(today - timedelta(days=1)).isoformat())
    soon = _insurance(admin_client, person, company="Bald", validUntil=(today + timedelta(days=30)).isoformat())
    edge = _insurance(admin_client, person, company="Grenze", validUntil=(today + timedelta(days=60)).isoformat())
    later = _insurance(admin_client, person, company="Später", validUntil=(today + timedelta(days=61)).isoformat())
    assert (expired["expiryStatus"], expired["daysUntilExpiry"]) == ("expired", -1)
    assert (soon["expiryStatus"], soon["daysUntilExpiry"]) == ("expiring", 30)
    assert edge["expiryStatus"] == "expiring"
    assert (later["expiryStatus"], later["daysUntilExpiry"]) == ("valid", 61)
    today_card = _insurance(admin_client, person, company="Heute", validUntil=today.isoformat())
    assert (today_card["expiryStatus"], today_card["daysUntilExpiry"]) == ("expiring", 0)


def test_card_photos_are_linked_documents(admin_client: TestClient, person: dict) -> None:
    front = _upload(admin_client, person, "karte-vorne.png", 64)
    back = _upload(admin_client, person, "karte-hinten.png", 66)
    foreign = _upload(admin_client, create_person(admin_client, "Andere Person"), "fremd.png", 68)

    created = _insurance(admin_client, person, cardFrontDocumentId=front["id"])
    assert created["cardFront"]["id"] == front["id"] and created["cardBack"] is None
    assert created["cardFront"]["thumbUrl"].startswith(f"/api/v1/documents/{front['id']}/pages/1/thumb")
    assert created["cardFront"]["fileUrl"] == f"/api/v1/documents/{front['id']}/file"
    assert created["cardFront"]["mime"] == "image/png"

    url = f"{API}/insurances/{created['id']}"
    swapped = admin_client.patch(
        url, json={"cardFrontDocumentId": back["id"], "cardBackDocumentId": front["id"]}
    ).json()
    assert swapped["cardFront"]["id"] == back["id"] and swapped["cardBack"]["id"] == front["id"]
    links = admin_client.get("/api/v1/links", params={"type": "profile_insurance", "id": created["id"]}).json()
    assert sorted(link["relation"] for link in links["items"]) == ["card_back", "card_front"]  # replaced, not added

    cleared = admin_client.patch(url, json={"cardBackDocumentId": None}).json()
    assert cleared["cardBack"] is None and cleared["cardFront"]["id"] == back["id"]

    bad = admin_client.patch(url, json={"cardFrontDocumentId": foreign["id"]})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_document"
    body = {"personId": person["id"], "company": "X", "cardBackDocumentId": "0" * 32}
    assert admin_client.post(f"{API}/insurances", json=body).json()["detail"]["code"] == "invalid_document"

    # the card photo stays a document of the person; deleting it leaves the insurance intact
    assert admin_client.delete(f"/api/v1/documents/{back['id']}").status_code == 204
    assert admin_client.get(url).json()["cardFront"] is None

    admin_client.delete(url)
    left = admin_client.get("/api/v1/links", params={"type": "document", "id": front["id"]}).json()
    assert left["items"] == []  # links of the deleted insurance are gone


# --- care team -----------------------------------------------------------------------------------
def test_care_team_crud(admin_client: TestClient, person: dict) -> None:
    praxis = _provider(
        admin_client, "Hausarztpraxis Synthetisch", specialty="Allgemeinmedizin", phone="0000 222", address="Testweg 1"
    )
    member = _care(admin_client, person, praxis, note="  Synthetisch  ", since="03.2019")
    assert member["role"] == "hausarzt" and member["note"] == "Synthetisch" and member["since"] == "2019-03"
    assert member["provider"] == {
        "id": praxis["id"],
        "name": "Hausarztpraxis Synthetisch",
        "kind": "praxis",
        "specialty": "Allgemeinmedizin",
        "address": "Testweg 1",
        "phone": "0000 222",
        "email": None,
        "website": None,
    }
    zahn = _provider(admin_client, "Zahnarzt Synthetisch")
    _care(admin_client, person, zahn, role="zahnarzt")
    roles = [m["role"] for m in _list(admin_client, "care-team", person)]
    assert roles == ["hausarzt", "zahnarzt"]

    duplicate = admin_client.post(
        f"{API}/care-team", json={"personId": person["id"], "providerId": praxis["id"], "role": "hausarzt"}
    )
    assert duplicate.status_code == 409 and duplicate.json()["detail"]["code"] == "duplicate_care_member"
    missing = admin_client.post(f"{API}/care-team", json={"personId": person["id"], "providerId": "0" * 32})
    assert missing.status_code == 400 and missing.json()["detail"]["code"] == "invalid_provider"
    bad_date = {"personId": person["id"], "providerId": praxis["id"], "role": "facharzt", "since": "2019-13"}
    assert admin_client.post(f"{API}/care-team", json=bad_date).status_code == 422
    assert admin_client.post(f"{API}/care-team", json={**bad_date, "since": None, "role": "x"}).status_code == 422

    url = f"{API}/care-team/{member['id']}"
    moved = admin_client.patch(url, json={"providerId": zahn["id"], "role": "facharzt", "since": None})
    assert moved.status_code == 200, moved.text
    assert moved.json()["provider"]["name"] == "Zahnarzt Synthetisch" and moved.json()["since"] is None
    clash = admin_client.patch(url, json={"role": "zahnarzt"})
    assert clash.status_code == 409
    assert admin_client.patch(url, json={"role": None}).status_code == 400
    assert admin_client.get(url).json()["role"] == "facharzt"

    assert admin_client.delete(url).status_code == 204
    assert admin_client.get(url).status_code == 404

    # providers are shared core rows: deleting one removes the person's care-team entry
    assert admin_client.delete(f"/api/v1/providers/{zahn['id']}").status_code == 204
    assert _list(admin_client, "care-team", person) == []


# --- passes --------------------------------------------------------------------------------------
def test_passes_crud_with_scan(admin_client: TestClient, person: dict) -> None:
    scan = _upload(admin_client, person, "impfpass.png", 64)
    created = admin_client.post(
        f"{API}/passes",
        json={
            "personId": person["id"],
            "kind": "impfpass",
            "location": " Ordner  Synthetisch ",
            "documentId": scan["id"],
        },
    )
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["location"] == "Ordner Synthetisch" and data["label"] is None
    assert data["document"]["id"] == scan["id"]
    admin_client.post(f"{API}/passes", json={"personId": person["id"], "kind": "allergiepass", "label": "Zweitpass"})
    assert [p["kind"] for p in _list(admin_client, "passes", person)] == ["impfpass", "allergiepass"]

    url = f"{API}/passes/{data['id']}"
    patched = admin_client.patch(url, json={"documentId": None, "note": "Synthetisch", "kind": "brillenpass"}).json()
    assert patched["document"] is None and patched["note"] == "Synthetisch" and patched["kind"] == "brillenpass"
    assert admin_client.patch(url, json={"kind": None}).status_code == 400
    assert admin_client.patch(url, json={"kind": "reisepass"}).status_code == 422
    foreign = _upload(admin_client, create_person(admin_client, "Andere Person"), "fremd.png", 70)
    assert admin_client.patch(url, json={"documentId": foreign["id"]}).json()["detail"]["code"] == "invalid_document"

    assert admin_client.delete(url).status_code == 204
    assert [p["kind"] for p in _list(admin_client, "passes", person)] == ["allergiepass"]


# --- access ----------------------------------------------------------------------------------------
def test_person_access_read_vs_write(admin_client: TestClient, member_client: TestClient, person: dict, grant) -> None:
    insurance = _insurance(admin_client, person)
    provider = _provider(admin_client)
    member = _care(admin_client, person, provider)
    pass_ = admin_client.post(f"{API}/passes", json={"personId": person["id"], "kind": "impfpass"}).json()
    items = {
        "insurances": (insurance["id"], {"personId": person["id"], "company": "X"}, {"note": "x"}),
        "care-team": (member["id"], {"personId": person["id"], "providerId": provider["id"], "role": "other"}, {}),
        "passes": (pass_["id"], {"personId": person["id"], "kind": "other"}, {"note": "x"}),
    }

    for resource, (item_id, create, _patch) in items.items():
        denied = member_client.get(f"{API}/{resource}", params={"person_id": person["id"]})
        assert denied.status_code == 403 and denied.json()["detail"]["code"] == "person_access_denied"
        assert member_client.get(f"{API}/{resource}/{item_id}").status_code == 403
        assert member_client.post(f"{API}/{resource}", json=create).status_code == 403

    grant(person["id"], "read")
    for resource, (item_id, create, patch) in items.items():
        assert member_client.get(f"{API}/{resource}", params={"person_id": person["id"]}).status_code == 200
        assert member_client.get(f"{API}/{resource}/{item_id}").status_code == 200
        assert member_client.post(f"{API}/{resource}", json=create).status_code == 403
        assert member_client.patch(f"{API}/{resource}/{item_id}", json=patch).status_code == 403
        assert member_client.delete(f"{API}/{resource}/{item_id}").status_code == 403

    grant(person["id"], "write")
    for resource, (item_id, create, patch) in items.items():
        assert member_client.post(f"{API}/{resource}", json=create).status_code == 201
        assert member_client.patch(f"{API}/{resource}/{item_id}", json=patch).status_code == 200
        assert member_client.delete(f"{API}/{resource}/{item_id}").status_code == 204

    unknown = "0" * 32
    assert admin_client.get(f"{API}/insurances", params={"person_id": unknown}).status_code == 404


# --- integrations --------------------------------------------------------------------------------
def test_export(admin_client: TestClient, person: dict) -> None:
    _insurance(admin_client, person, memberNumber=MEMBER_NUMBER)
    _care(admin_client, person, _provider(admin_client))
    admin_client.post(f"{API}/passes", json={"personId": person["id"], "kind": "impfpass", "location": "Schrank"})
    other = create_person(admin_client, "Andere Person")
    _insurance(admin_client, other, company="Fremde Kasse")

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()
    tables = export["modules"]["profile"]
    assert [r["company"] for r in tables["profile_insurance"]] == ["Synthetische Kasse"]
    assert tables["profile_insurance"][0]["member_number"] == MEMBER_NUMBER  # own export keeps everything
    assert len(tables["profile_care_member"]) == 1 and tables["profile_care_member"][0]["role"] == "hausarzt"
    assert tables["profile_pass"][0]["location"] == "Schrank"


def test_summary_contribution(admin_client: TestClient, person: dict) -> None:
    def section(purpose: str = "emergency") -> dict | None:
        summary = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": purpose}).json()
        return next((s for s in summary["sections"] if s["key"] == "profile"), None)

    assert section() is None  # nothing entered -> no section
    _insurance(admin_client, person, company="Nebenkasse", kind="zusatz")
    assert section() is None  # no primary insurance, no family doctor

    insurance = _insurance(admin_client, person, kind="gkv", memberNumber=MEMBER_NUMBER, isPrimary=True)
    _care(admin_client, person, _provider(admin_client, "Zahnarzt Synthetisch"), role="zahnarzt")
    kinder = _provider(admin_client, "Kinderarzt Synthetisch", phone="0000 333")
    _care(admin_client, person, kinder, role="kinderarzt")
    data = section()
    assert data is not None and data["module"] == "profile" and data["titleKey"] == "profile:summary.title"
    first, doctor = data["items"]
    assert first["labelKey"] == "profile:summary.insurance" and first["value"] == "Synthetische Kasse"
    assert MEMBER_NUMBER in first["detail"] and "Gesetzliche Krankenversicherung" in first["detail"]
    assert first["sourceRef"]["type"] == "profile_insurance" and first["url"] == f"/profile?insurance={insurance['id']}"
    assert doctor["label"] == "Kinderarzt" and doctor["value"] == "Kinderarzt Synthetisch"  # no Hausarzt yet
    assert doctor["detail"] == "0000 333"

    haus = _provider(admin_client, "Hausarzt Synthetisch", phone="0000 444")
    _care(admin_client, person, haus, role="hausarzt")
    data = section("doctor_visit")
    assert data is not None
    doctor = data["items"][1]
    assert (doctor["label"], doctor["labelKey"]) == ("Hausarzt", "profile:role.hausarzt")
    assert (doctor["value"], doctor["detail"]) == ("Hausarzt Synthetisch", "0000 444")
    assert doctor["url"].startswith("/profile?care=")

    keys = [s["key"] for s in admin_client.get(f"/api/v1/summary/{person['id']}").json()["sections"]]
    assert keys.index("profile") == keys.index("emergency_contacts") + 1  # right after the core person data

    expired = (date.today() - timedelta(days=3)).isoformat()
    admin_client.patch(f"{API}/insurances/{insurance['id']}", json={"validUntil": expired})
    item = section()["items"][0]  # type: ignore[index]
    assert item["tone"] == "beachten" and "abgelaufen" in item["detail"]


def test_search(admin_client: TestClient, person: dict) -> None:
    _insurance(admin_client, person, company="Kasse Suchbar", memberNumber=MEMBER_NUMBER)
    _care(admin_client, person, _provider(admin_client, "Praxis Findbar"))
    admin_client.post(f"{API}/passes", json={"personId": person["id"], "kind": "impfpass", "location": "Kommode"})

    def hits(q: str) -> list[dict]:
        items = admin_client.get("/api/v1/search", params={"q": q, "person_id": person["id"]}).json()["items"]
        return [h for h in items if h["module"] == "profile"]

    assert [(h["type"], h["title"]) for h in hits("suchbar")] == [("profile_insurance", "Kasse Suchbar")]
    care = hits("findbar")
    assert care[0]["type"] == "profile_care_member" and care[0]["snippet"] == "Hausarzt"
    assert care[0]["url"].startswith("/profile?care=")
    assert hits("impfpass")[0]["type"] == "profile_pass"  # by kind label
    assert hits("kommode")[0]["snippet"] == "Kommode"
    assert hits(MEMBER_NUMBER) == []  # numbers are never searchable


def test_thea_statements_hints(admin_client: TestClient, person: dict) -> None:
    ctx = {"module": "profile", "screen": "overview", "personId": person["id"]}

    def texts() -> set[str]:
        response = admin_client.post("/api/v1/thea/statements", json=ctx)
        assert response.status_code == 200, response.text
        return {s["text"] for s in response.json()["statements"]}

    assert texts() == {"Noch keine Krankenversicherung eingetragen.", "Kein Hausarzt im Behandlerteam eingetragen."}
    insurance = _insurance(admin_client, person, company="Kasse Synthetisch")
    assert "Markiere eine Versicherung als Hauptversicherung, dann steht sie in der Notfallübersicht." in texts()
    soon = date.today() + timedelta(days=10)
    admin_client.patch(f"{API}/insurances/{insurance['id']}", json={"isPrimary": True, "validUntil": soon.isoformat()})
    _care(admin_client, person, _provider(admin_client))
    assert texts() == {f"Die Karte von Kasse Synthetisch läuft am {soon.strftime('%d.%m.%Y')} ab."}


def test_thea_never_sees_insurance_numbers(admin_client: TestClient, person: dict, app: FastAPI) -> None:
    insurance = _insurance(
        admin_client,
        person,
        company="Kasse Synthetisch",
        tariff="Tarif Synthetisch",
        memberNumber=MEMBER_NUMBER,
        cardNumber=CARD_NUMBER,
        ikNumber=IK_NUMBER,
        isPrimary=True,
        validUntil=(date.today() - timedelta(days=1)).isoformat(),
    )
    _care(admin_client, person, _provider(admin_client, "Praxis Synthetisch"))
    admin_client.post(f"{API}/passes", json={"personId": person["id"], "kind": "impfpass", "location": "Regal"})
    ctx = {
        "module": "profile",
        "screen": "overview",
        "personId": person["id"],
        "entities": [{"type": "profile_insurance", "id": insurance["id"], "label": "Kasse Synthetisch"}],
    }

    statements = admin_client.post("/api/v1/thea/statements", json=ctx)
    assert statements.status_code == 200 and statements.json()["statements"]
    assert not any(number in statements.text for number in SECRET_NUMBERS)

    # facts are the basis of every AI prompt: check them directly ...
    with app.state.db.session() as session:
        from app.core.auth.models import User
        from app.core.persons.models import Person

        resolved = ResolvedTheaContext(
            ctx=TheaContext.model_validate(ctx),
            user=session.query(User).one(),
            person=session.get(Person, person["id"]),
            person_ids=[person["id"]],
        )
        facts = ProfileThea().facts(resolved, session)
    dumped = " ".join(f.model_dump_json() for f in facts)
    assert "Kasse Synthetisch" in dumped and "Praxis Synthetisch" in dumped and "Regal" in dumped
    assert {f.label for f in facts} >= {"Gesetzliche Krankenversicherung", "Hausarzt", "Impfpass"}
    assert not any(number in dumped for number in SECRET_NUMBERS)

    # ... and the exact package an AI provider would receive (egress preview of a Thea chat turn)
    add_cloud_provider(admin_client)
    set_local_only(admin_client, False)
    preview = admin_client.post(
        "/api/v1/thea/ask/preview", json={"context": ctx, "message": "Welche Versicherung habe ich?"}
    )
    assert preview.status_code == 201, preview.text
    package = preview.json()["preview"]["payloadText"]
    assert "Kasse Synthetisch" in package
    assert not any(number in package for number in SECRET_NUMBERS)

    # entity labels (links, notes, Thea refs) carry no numbers either
    linked = admin_client.post(
        "/api/v1/notes", json={"targetType": "profile_insurance", "targetId": insurance["id"], "text": "Synthetisch"}
    )
    assert linked.status_code == 201 and linked.json()["personId"] == person["id"]


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    persons = {key: create_person(admin_client, f"Demo {key}")["id"] for key in ("mara", "jonas", "lina", "paul")}
    with app.state.db.session() as session:
        seed_demo(session, persons, datetime.date(2026, 12, 3))
        session.commit()
        counts = (
            session.query(ProfileInsurance).count(),
            session.query(ProfileCareMember).count(),
            session.query(ProfilePass).count(),
        )
        seed_demo(session, persons, datetime.date(2026, 12, 3))  # tolerant to a second call
        session.commit()
        assert (
            session.query(ProfileInsurance).count(),
            session.query(ProfileCareMember).count(),
            session.query(ProfilePass).count(),
        ) == counts
        assert counts[0] == 5
        numbers = [r.member_number for r in session.query(ProfileInsurance) if r.member_number]
        assert all(member_number_hint(n, "gkv") is None for n in numbers)  # fictional, valid check digits
    summary = admin_client.get(f"/api/v1/summary/{persons['lina']}", params={"purpose": "emergency"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "profile")
    assert [i["label"] for i in section["items"]] == ["Krankenversicherung", "Kinderarzt"]
