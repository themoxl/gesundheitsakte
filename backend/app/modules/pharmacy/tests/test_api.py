"""Hausapotheke API: CRUD for person and household items, access rule, scan parse, expiry states, overview,
stock sync + Reichweite, reminders, settings, capture, providers, demo. Synthetic data only."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.modules.medcommon.barcodes import GS, RS
from app.modules.medcommon.codes import ppn_for_pzn
from app.modules.medcommon.expiry import add_months, last_day_of_month
from app.modules.medications.demo import synthetic_pzn
from app.modules.pharmacy.demo import seed_demo
from app.modules.pharmacy.models import PharmacyItem
from app.modules.pharmacy.service import today_local
from tests.helpers import create_person

API = "/api/v1/pharmacy"
PZN = synthetic_pzn(500)


def item(client: TestClient, person_id: str | None = None, **extra: object) -> dict:
    body = {"personId": person_id, "name": "Testmittel Beispiel", "quantity": 20, "unit": "Stück", **extra}
    response = client.post(f"{API}/items", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def iso(day: date) -> str:
    return day.isoformat()


def test_crud_person_and_household(admin_client: TestClient, person: dict) -> None:
    today = today_local()
    own = item(admin_client, person["id"], expiry=iso(add_months(today, 6)), location="Bad", pzn=PZN, batch="B1")
    assert own["household"] is False and own["expiryState"] == "ok" and own["pznValid"] is True
    house = item(admin_client, None, name="Haushaltsmittel", expiry="2027-03-01", expiryPrecision="month")
    assert house["household"] and house["expiry"] == "2027-03-31"  # month precision -> last day of month

    listed = admin_client.get(f"{API}/items", params={"person_id": person["id"]}).json()
    assert {i["id"] for i in listed["items"]} == {own["id"], house["id"]}
    only_house = admin_client.get(f"{API}/items", params={"scope": "household"}).json()
    assert [i["id"] for i in only_house["items"]] == [house["id"]]
    assert admin_client.get(f"{API}/items", params={"q": "bad"}).json()["total"] == 1

    patched = admin_client.patch(f"{API}/items/{own['id']}", json={"remaining": 5, "openedAt": iso(today)}).json()
    assert patched["remaining"] == 5 and patched["remainingCountedOn"] == iso(today)
    moved = admin_client.patch(f"{API}/items/{own['id']}", json={"personId": None}).json()
    assert moved["household"] is True
    assert admin_client.get(f"{API}/locations").json() == ["Bad"]

    bad = admin_client.post(f"{API}/items", json={"name": "X", "pzn": "01234563"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_pzn"
    assert admin_client.delete(f"{API}/items/{house['id']}").status_code == 204
    assert admin_client.get(f"{API}/items/{house['id']}").status_code == 404


def test_access_rule(admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable) -> None:
    own = item(admin_client, person["id"])
    house = item(admin_client, None, name="Haushalt")
    # no grant: person items blocked, household readable (core rule for person-less data) but not writable
    assert member_client.get(f"{API}/items/{own['id']}").status_code == 403
    assert member_client.get(f"{API}/items", params={"person_id": person["id"]}).status_code == 403
    assert member_client.get(f"{API}/items/{house['id']}").status_code == 200
    assert [i["id"] for i in member_client.get(f"{API}/items").json()["items"]] == [house["id"]]
    denied = member_client.patch(f"{API}/items/{house['id']}", json={"remaining": 1})
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "household_write_denied"
    assert member_client.post(f"{API}/items", json={"name": "Neu"}).status_code == 403
    grant(person["id"], "read")
    assert member_client.get(f"{API}/items", params={"person_id": person["id"]}).json()["total"] == 2
    assert member_client.patch(f"{API}/items/{house['id']}", json={"remaining": 1}).status_code == 403
    assert member_client.patch(f"{API}/items/{own['id']}", json={"remaining": 1}).status_code == 403
    grant(person["id"], "write")
    assert member_client.patch(f"{API}/items/{house['id']}", json={"remaining": 1}).status_code == 200
    assert member_client.post(f"{API}/items", json={"name": "Neu"}).status_code == 201
    other = create_person(admin_client, "Andere Person")
    assert member_client.post(f"{API}/items", json={"name": "X", "personId": other["id"]}).status_code == 403
    assert member_client.put(f"{API}/settings", json={"reorderLeadDays": 3}).status_code == 403


def test_scan_parse(admin_client: TestClient, person: dict) -> None:
    raw = "[)>" + RS + "06" + GS + f"9N{ppn_for_pzn(PZN)}" + GS + "1TCH42" + GS + "D290600" + GS + "SSN1" + RS + "\x04"
    first = admin_client.post(f"{API}/scan/parse", json={"raw": raw}).json()
    assert first["scan"]["format"] == "ifa" and first["scan"]["pzn"] == PZN
    assert first["known"] is None and first["suggestion"]["name"] is None
    assert first["suggestion"]["expiry"] == "2029-06-30" and first["suggestion"]["expiryPrecision"] == "month"
    admin_client.put(f"/api/v1/medications/pzn/{PZN}", json={"name": "Scanmittel", "packSize": 30, "packUnit": "Stück"})
    item(admin_client, person["id"], name="Scanmittel", pzn=PZN, serial="SN1", batch="CH42", source="scan", rawCode=raw)
    second = admin_client.post(f"{API}/scan/parse", json={"raw": raw}).json()
    assert second["known"]["name"] == "Scanmittel" and second["suggestion"]["quantity"] == 30
    assert len(second["duplicates"]) == 1
    same_batch = admin_client.post(f"{API}/scan/parse", json={"raw": raw.replace("SSN1", "SSN2")}).json()
    assert same_batch["scan"]["batch"] == "CH42" and same_batch["duplicates"] == []
    otc = admin_client.post(f"{API}/scan/parse", json={"raw": f"-{PZN}"}).json()
    assert otc["scan"]["format"] == "code39" and otc["suggestion"]["expiry"] is None
    junk = admin_client.post(f"{API}/scan/parse", json={"raw": "???"}).json()
    assert junk["scan"]["format"] == "unknown" and junk["scan"]["checks"][0]["status"] == "fail"


def test_expiry_states_and_overview(admin_client: TestClient, person: dict) -> None:
    today = today_local()
    item(admin_client, person["id"], name="Abgelaufen", expiry=iso(today - timedelta(days=1)))
    item(admin_client, person["id"], name="Bald", expiry=iso(today + timedelta(days=20)))
    item(admin_client, None, name="Später", expiry=iso(add_months(today, 8)))
    item(admin_client, None, name="Ohne Datum")
    opened = item(
        admin_client,
        person["id"],
        name="Angebrochen",
        expiry=iso(add_months(today, 12)),
        openedAt=iso(today - timedelta(days=25)),
        useWithinDays=28,
    )
    assert opened["expiryState"] == "soon" and opened["expirySource"] == "opened"
    assert opened["effectiveExpiry"] == iso(today + timedelta(days=3))
    item(admin_client, person["id"], name="Entsorgt", expiry=iso(today - timedelta(days=100)), status="disposed")
    overview = admin_client.get(f"{API}/overview", params={"person_id": person["id"]}).json()
    assert overview["counts"] == {"ok": 1, "soon": 2, "expired": 1, "unknown": 1}
    assert overview["opened"] == 1 and overview["soonMonths"] == 3
    household = admin_client.get(f"{API}/overview").json()
    assert household["counts"] == {"ok": 1, "soon": 0, "expired": 0, "unknown": 1}
    expired = admin_client.get(f"{API}/items", params={"person_id": person["id"], "state": "expired"}).json()
    assert [i["name"] for i in expired["items"]] == ["Abgelaufen", "Entsorgt"]


def _medication(client: TestClient, person_id: str, **extra: object) -> dict:
    body = {
        "personId": person_id,
        "name": "Dauermittel Beispiel",
        "schedule": {"morning": "1", "evening": "1", "unit": "Stück"},
        **extra,
    }
    response = client.post("/api/v1/medications/medications", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_record_receipt_updates_inventory_and_reach_once(admin_client: TestClient, person: dict) -> None:
    med = _medication(admin_client, person["id"])
    url = f"{API}/medications/{med['id']}"
    received_on = iso(today_local() - timedelta(days=2))
    expiry = add_months(today_local(), 12)
    pack = {"name": med["name"], "pzn": PZN, "batch": "B1", "quantity": 50, "unit": "Tabletten", "source": "scan"}
    body = {
        "id": "a" * 32,
        "receivedOn": received_on,
        "packages": [
            {**pack, "serial": "S1", "expiry": iso(expiry), "expiryPrecision": "month"},
            {**pack, "serial": "S2", "expiry": iso(add_months(expiry, 1))},
        ],
    }
    recorded = admin_client.post(f"{url}/receipts", json=body)
    assert recorded.status_code == 201, recorded.text
    receipt = {"id": body["id"], "receivedOn": received_on, "packageCount": 2}
    assert recorded.json() == receipt
    assert admin_client.post(f"{url}/receipts", json=body).json() == receipt
    conflict = admin_client.post(f"{url}/receipts", json={**body, "packages": [pack]})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "receipt_id_conflict"

    inventory = admin_client.get(f"{url}/inventory").json()
    assert inventory["receipts"] == [receipt]
    first, second = inventory["items"]
    assert first["receiptId"] == second["receiptId"] == receipt["id"]
    assert first["serial"] == "S1" and second["serial"] == "S2"
    assert first["expiry"] == iso(last_day_of_month(expiry.year, expiry.month))
    assert second["expiry"] == iso(add_months(expiry, 1))
    reach = admin_client.get(f"/api/v1/medications/medications/{med['id']}").json()["reach"]
    assert reach["stock"] == 100 and reach["days"] == 50

    admin_client.patch(f"{API}/items/{first['id']}", json={"status": "used_up"})
    assert len(admin_client.get(f"{url}/inventory").json()["items"]) == 1
    assert admin_client.get(f"{url}/inventory").json()["receipts"] == [receipt]
    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()["modules"]["pharmacy"]
    assert export["pharmacy_receipt"][0]["id"] == receipt["id"]


def test_receipt_serial_conflict_rolls_back_and_unserialized_packs_expand(
    admin_client: TestClient, person: dict
) -> None:
    med = _medication(admin_client, person["id"])
    url = f"{API}/medications/{med['id']}"
    pack = {"name": med["name"], "quantity": 20, "pzn": PZN, "serial": "S1", "batch": "B1"}
    body = {"id": "b" * 32, "packages": [pack, pack]}
    failed = admin_client.post(f"{url}/receipts", json=body)
    assert failed.status_code == 409 and failed.json()["detail"]["code"] == "duplicate_package"
    assert admin_client.get(f"{url}/inventory").json()["items"] == []
    assert admin_client.get(f"{url}/inventory").json()["receipts"] == []
    serialized_count = admin_client.post(f"{url}/receipts", json={**body, "packages": [{**pack, "count": 2}]})
    assert serialized_count.status_code == 400
    assert serialized_count.json()["detail"]["code"] == "serialized_package_count"

    body["packages"] = [{**pack, "serial": None, "count": 2}, pack]
    result = admin_client.post(f"{url}/receipts", json=body)
    assert result.status_code == 201, result.text
    assert result.json()["packageCount"] == 3
    inventory = admin_client.get(f"{url}/inventory").json()
    assert len(inventory["items"]) == 3
    assert [entry["serial"] for entry in inventory["items"]].count(None) == 2
    existing = admin_client.post(f"{API}/items", json={**pack, "personId": person["id"]})
    assert existing.status_code == 409 and existing.json()["detail"]["code"] == "duplicate_package"


def test_inventory_and_receipt_follow_person_access(
    admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable
) -> None:
    med = _medication(admin_client, person["id"])
    url = f"{API}/medications/{med['id']}"
    body = {"id": "c" * 32, "packages": [{"name": med["name"]}]}
    assert member_client.get(f"{url}/inventory").status_code == 403
    grant(person["id"], "read")
    assert member_client.get(f"{url}/inventory").status_code == 200
    assert member_client.post(f"{url}/receipts", json=body).status_code == 403
    grant(person["id"], "write")
    assert member_client.post(f"{url}/receipts", json=body).status_code == 201


def test_stock_sync_and_reach(admin_client: TestClient, person: dict) -> None:
    today = today_local()
    med = _medication(admin_client, person["id"])
    linkable = admin_client.get(f"{API}/medications", params={"person_id": person["id"]}).json()
    assert linkable[0]["medicationId"] == med["id"] and linkable[0]["status"] == "no_stock"
    a = item(admin_client, person["id"], medicationId=med["id"], remaining=10, unit="Tabletten")
    b = item(admin_client, person["id"], medicationId=med["id"], quantity=20, unit="Stück")  # unopened full pack
    item(admin_client, person["id"], medicationId=med["id"], quantity=50, expiry=iso(today - timedelta(days=1)))
    reach = admin_client.get(f"{API}/overview", params={"person_id": person["id"]}).json()["reach"][0]
    assert reach["status"] == "ok" and reach["stock"] == 30 and reach["days"] == 15 and reach["itemCount"] == 2
    assert reach["reachUntil"] == iso(today + timedelta(days=15))
    admin_client.patch(f"{API}/items/{b['id']}", json={"status": "used_up"})
    assert admin_client.get(f"/api/v1/medications/medications/{med['id']}").json()["reach"]["days"] == 5
    admin_client.delete(f"{API}/items/{a['id']}")
    assert admin_client.get(f"/api/v1/medications/medications/{med['id']}").json()["reach"]["status"] == "no_stock"
    ml = item(admin_client, person["id"], medicationId=med["id"], quantity=100, unit="ml")
    assert admin_client.get(f"/api/v1/medications/medications/{med['id']}").json()["reach"]["status"] == "unit_mismatch"
    # deleting the medication unlinks the packages (FK on the shared supply table)
    admin_client.delete(f"/api/v1/medications/medications/{med['id']}")
    assert admin_client.get(f"{API}/items/{ml['id']}").json()["medicationId"] is None
    other = create_person(admin_client, "Andere Person")
    wrong = admin_client.post(f"{API}/items", json={"name": "X", "personId": other["id"], "medicationId": med["id"]})
    assert wrong.status_code == 400


def test_reminders(admin_client: TestClient, person: dict) -> None:
    today = today_local()
    soon = item(admin_client, person["id"], name="Bald weg", expiry=iso(today + timedelta(days=30)))
    item(admin_client, person["id"], name="Lange gut", expiry=iso(add_months(today, 12)))
    item(admin_client, None, name="Haushalt alt", expiry=iso(today - timedelta(days=3)))
    med = _medication(admin_client, person["id"])
    item(admin_client, person["id"], medicationId=med["id"], remaining=8, expiry=iso(add_months(today, 12)))

    synced = admin_client.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()
    assert synced["created"] == 2  # expiry of "Bald weg" + Rezept holen (4 days of supply)
    reminders = admin_client.get("/api/v1/reminders", params={"person_id": person["id"]}).json()["items"]
    titles = sorted(r["title"] for r in reminders if r["sourceModule"] == "pharmacy")
    assert titles[0].startswith("Bald weg: läuft am") and titles[1].startswith("Rezept holen: Dauermittel Beispiel")
    assert any(r["targetId"] == soon["id"] for r in reminders)
    # household reminders go to the configured person only
    settings = admin_client.put(f"{API}/settings", json={"householdPersonId": person["id"], "reorderLeadDays": 2})
    assert settings.json() == {"householdPersonId": person["id"], "reorderLeadDays": 2}
    again = admin_client.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()
    assert again["created"] == 1
    assert admin_client.post("/api/v1/reminders/sync", params={"person_id": person["id"]}).json()["created"] == 0


def test_package_photo_capture(admin_client: TestClient, person: dict) -> None:
    payload = {
        "name": "Fotomittel Beispiel",
        "pzn": PZN,
        "expiry_text": "Verw. bis 03/2028",
        "batch": "L77",
        "quantity": 24,
        "unit": "Stück",
        "household": True,
    }
    capture = admin_client.post(
        "/api/v1/capture", json={"personId": person["id"], "kind": "pharmacy.package_photo", "payload": payload}
    ).json()
    assert capture["payload"]["expiry"] == "2028-03-31" and capture["payload"]["expiry_precision"] == "month"
    assert all(c["status"] != "fail" for c in capture["checks"])
    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    ref = applied["appliedRefs"][0]
    assert ref["type"] == "pharmacy_item"
    created = admin_client.get(f"{API}/items/{ref['id']}").json()
    assert created["household"] and created["source"] == "photo" and created["expiry"] == "2028-03-31"
    assert admin_client.get(f"/api/v1/medications/pzn/{PZN}").json()["packSize"] == 24
    # name known now: a second photo without name gets it from the cache
    second = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "pharmacy.package_photo", "payload": {"pzn": PZN}},
    ).json()
    assert second["payload"]["name"] == "Fotomittel Beispiel" and second["payload"]["name_from_cache"]
    assert any(c["rule"] == "expiry_present" and c["status"] == "warn" for c in second["checks"])
    nameless = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "pharmacy.package_photo", "payload": {"expiry_text": "01/2020"}},
    ).json()
    rules = {c["rule"]: c["status"] for c in nameless["checks"]}
    assert rules["name_required"] == "fail" and rules["plausible"] == "warn"


def test_providers(admin_client: TestClient, person: dict) -> None:
    today = today_local()
    pid = person["id"]
    expired = item(admin_client, pid, name="Altmittel", expiry=iso(today - timedelta(days=5)))
    item(admin_client, pid, name="Monatsmittel", expiry=iso(last_day_of_month(today.year, today.month)))
    item(admin_client, None, name="Ibu Beispiel", openedAt=iso(today), expiry=iso(add_months(today, 2)))
    item(admin_client, None, name="Ibu Beispiel", openedAt=iso(today - timedelta(days=3)))

    ctx = {"module": "pharmacy", "screen": "list", "personId": pid}
    texts = [s["text"] for s in admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]]
    assert "1 Packung ist laut Datum abgelaufen [Q1]." in texts
    assert any("diesen Monat ab" in x for x in texts)
    assert any("in den nächsten 3 Monaten ab" in x for x in texts)
    assert "Ibu Beispiel: 2 offene Packungen." in texts
    assert not any("verwendbar" in x.lower() and "noch" in x.lower() for x in texts)
    sel = {**ctx, "selection": {"type": "pharmacy_item", "id": expired["id"]}}
    first = admin_client.post("/api/v1/thea/statements", json=sel).json()["statements"][0]
    assert first["text"].startswith("Altmittel: Verfallsdatum") and first["sources"][0]["id"] == "Q1"
    family = admin_client.post("/api/v1/thea/statements", json={"module": "pharmacy", "screen": "list"}).json()
    assert all("Altmittel" not in s["text"] for s in family["statements"])

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": pid}).json()["items"]
    assert any(e["id"] == f"pharmacy:pharmacy_item:{expired['id']}:expired" for e in timeline)
    export = admin_client.get("/api/v1/export", params={"person_id": pid}).json()["modules"]["pharmacy"]
    assert len(export["pharmacy_item"]) == 2  # household items only in the all-persons export
    assert len(admin_client.get("/api/v1/export").json()["modules"]["pharmacy"]["pharmacy_item"]) == 4
    hits = admin_client.get("/api/v1/search", params={"q": "Ibu Beispiel"}).json()["items"]
    assert any(h["type"] == "pharmacy_item" and h["personId"] is None for h in hits)
    note = admin_client.post(
        "/api/v1/notes", json={"targetType": "pharmacy_item", "targetId": expired["id"], "text": "x"}
    )
    assert note.status_code == 201 and note.json()["personId"] == pid


def test_seed_demo(admin_client: TestClient, app: FastAPI) -> None:
    from app.modules.medications.demo import seed_demo as seed_medications

    persons = {
        "jonas": create_person(admin_client, "Jonas Beispiel")["id"],
        "paul": create_person(admin_client, "Paul Beispiel")["id"],
    }
    today = today_local()
    with app.state.db.session() as session:
        seed_demo(session, {}, today)  # tolerates an empty family / no medications
        session.rollback()
        assert session.scalar(select(func.count()).select_from(PharmacyItem)) == 0
        seed_medications(session, persons, today)
        seed_demo(session, persons, today)
        session.commit()
        assert session.scalar(select(func.count()).select_from(PharmacyItem)) == 7
    overview = admin_client.get(f"{API}/overview", params={"person_id": persons["jonas"]}).json()
    ramipril = next(r for r in overview["reach"] if r["name"].startswith("Ramipril"))
    assert ramipril["status"] == "ok" and ramipril["days"] == 12
    assert admin_client.get(f"{API}/overview").json()["counts"]["expired"] == 1
