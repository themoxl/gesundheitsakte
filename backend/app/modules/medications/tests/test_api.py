"""Medications API: CRUD, schedule history, plan, access, PZN cache, ATC, BMP capture flow, providers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.medications.demo import synthetic_pzn
from app.modules.medications.service import today_local
from app.modules.medications.tests.bmp_samples import PZN_A, PZN_B, latin1_b64, multi_page, single_page
from tests.helpers import create_person

API = "/api/v1/medications"


def create(client: TestClient, person_id: str, **extra: object) -> dict:
    body = {
        "personId": person_id,
        "name": "Testpril Beispiel",
        "strength": "5 mg",
        "form": "Tabletten",
        "ingredients": [{"name": "Testpril", "strength": "5 mg"}],
        "reason": "Blutdruck",
        "startDate": "2026-01-12",
        "schedule": {"morning": "1", "midday": "0", "evening": "1", "night": "0", "unit": "Stück"},
        **extra,
    }
    response = client.post(f"{API}/medications", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_crud_and_schedule_history(admin_client: TestClient, person: dict) -> None:
    med = create(admin_client, person["id"])
    assert med["schedule"]["label"] == "1-0-1-0" and med["schedule"]["dailyAmount"] == 2
    assert med["schedule"]["validFrom"] == "2026-01-12"
    assert med["reach"]["status"] == "no_stock"

    listed = admin_client.get(f"{API}/medications", params={"person_id": person["id"]}).json()
    assert listed["total"] == 1 and listed["items"][0]["schedule"]["unit"] == "Stück"

    changed = admin_client.put(
        f"{API}/medications/{med['id']}/schedule",
        json={"morning": "1/2", "evening": "1/2", "unit": "Stück", "validFrom": "2026-06-01"},
    ).json()
    assert changed["schedule"]["label"] == "1/2-0-1/2-0" and changed["schedule"]["dailyAmount"] == 1
    history = changed["schedules"]
    assert len(history) == 2 and history[0]["validTo"] == "2026-06-01" and history[1]["validTo"] is None

    text = admin_client.put(
        f"{API}/medications/{med['id']}/schedule",
        json={"kind": "text", "text": "nach Rücksprache", "validFrom": "2026-06-01"},
    ).json()
    assert len(text["schedules"]) == 2  # same day -> replaces instead of duplicating
    assert text["schedule"]["label"] == "nach Rücksprache" and text["schedule"]["dailyAmount"] is None

    patched = admin_client.patch(f"{API}/medications/{med['id']}", json={"status": "paused", "notes": "x"}).json()
    assert patched["status"] == "paused" and patched["notes"] == "x"
    assert (
        admin_client.get(f"{API}/medications", params={"person_id": person["id"], "status": "active"}).json()["total"]
        == 0
    )

    assert admin_client.delete(f"{API}/medications/{med['id']}").status_code == 204
    assert admin_client.get(f"{API}/medications/{med['id']}").status_code == 404


def test_validation(admin_client: TestClient, person: dict) -> None:
    bad = admin_client.post(f"{API}/medications", json={"personId": person["id"], "name": "X", "pzn": "01234563"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_pzn"
    ok = admin_client.post(f"{API}/medications", json={"personId": person["id"], "name": "X", "pzn": "PZN-1234562"})
    assert ok.status_code == 201 and ok.json()["pzn"] == "01234562"
    dates = admin_client.post(
        f"{API}/medications",
        json={"personId": person["id"], "name": "X", "startDate": "2026-05-01", "endDate": "2026-04-01"},
    )
    assert dates.json()["detail"]["code"] == "end_before_start"
    dose = admin_client.post(
        f"{API}/medications", json={"personId": person["id"], "name": "X", "schedule": {"morning": "viel"}}
    )
    assert dose.status_code == 422
    text = admin_client.post(
        f"{API}/medications", json={"personId": person["id"], "name": "X", "schedule": {"kind": "text"}}
    )
    assert text.status_code == 422


def test_member_access(admin_client: TestClient, member_client: TestClient, person: dict, grant: Callable) -> None:
    med = create(admin_client, person["id"])
    denied = member_client.get(f"{API}/medications", params={"person_id": person["id"]})
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "person_access_denied"
    assert member_client.get(f"{API}/medications/{med['id']}").status_code == 403
    assert member_client.get(f"{API}/plan", params={"person_id": person["id"]}).status_code == 403
    grant(person["id"], "read")
    assert member_client.get(f"{API}/medications", params={"person_id": person["id"]}).json()["total"] == 1
    assert member_client.patch(f"{API}/medications/{med['id']}", json={"notes": "x"}).status_code == 403
    assert member_client.post(f"{API}/medications", json={"personId": person["id"], "name": "Y"}).status_code == 403
    # read-only members cannot change the shared PZN cache
    assert member_client.put(f"{API}/pzn/01234562", json={"name": "Testname"}).status_code == 403


def test_plan_layout(admin_client: TestClient, person: dict) -> None:
    create(admin_client, person["id"])
    create(admin_client, person["id"], name="Bedarfsmittel Beispiel", asNeeded=True, schedule=None)
    create(admin_client, person["id"], name="Pausiert Beispiel", status="paused")
    plan = admin_client.get(f"{API}/plan", params={"person_id": person["id"]}).json()
    assert [s["key"] for s in plan["sections"]] == ["regular", "as_needed"]
    row = plan["sections"][0]["rows"][0]
    assert (row["morning"], row["midday"], row["evening"], row["night"]) == ("1", "0", "1", "0")
    assert row["ingredients"] == "Testpril 5 mg" and row["reason"] == "Blutdruck"
    assert plan["lastChangedAt"] is not None and plan["person"]["displayName"] == person["displayName"]


def test_pzn_cache(admin_client: TestClient) -> None:
    assert admin_client.get(f"{API}/pzn/01234562").status_code == 404
    saved = admin_client.put(
        f"{API}/pzn/1234562",
        json={"name": "Testmittel Beispiel", "strength": "10 mg", "packSize": 50, "packUnit": "Stück"},
    )
    assert saved.status_code == 200 and saved.json()["pzn"] == "01234562" and saved.json()["valid"]
    assert admin_client.get(f"{API}/pzn/-01234562").json()["name"] == "Testmittel Beispiel"
    assert admin_client.put(f"{API}/pzn/01234563", json={"name": "x"}).json()["detail"]["code"] == "invalid_pzn"


def test_atc_search(admin_client: TestClient, app: FastAPI, tmp_path) -> None:
    from app.modules.medications.atc_import import import_atc

    source = tmp_path / "atc.csv"
    lines = ["ATC-Code;ATC-Bedeutung;DDD-Info", "C;Kardiovaskuläres System;", "C09AA05;Ramipril;2,5 mg O"]
    source.write_text("\n".join([*lines, "N02BE01;Paracetamol;3 g O", ""]), encoding="utf-8")
    with app.state.db.session() as session:
        assert import_atc(session, source, source_version="Test") == 3
        session.commit()
    assert admin_client.get(f"{API}/atc-status").json() == {"count": 3, "sourceVersion": "Test"}
    hits = admin_client.get(f"{API}/atc", params={"q": "rami"}).json()
    assert hits == [{"code": "C09AA05", "name": "Ramipril", "level": 5}]
    assert [h["code"] for h in admin_client.get(f"{API}/atc", params={"q": "c09"}).json()] == ["C09AA05"]
    med = admin_client.post(
        f"{API}/medications",
        json={"personId": create_person(admin_client, "Atc Test")["id"], "name": "R", "atc": "c09aa05"},
    ).json()
    assert med["atc"] == "C09AA05" and med["atcName"] == "Ramipril"


# --- BMP ---------------------------------------------------------------------------------------------


def test_bmp_parse_endpoint(admin_client: TestClient, person: dict) -> None:
    admin_client.put(f"{API}/pzn/{PZN_A}", json={"name": "Statin Beispiel", "strength": "20 mg"})
    result = admin_client.post(f"{API}/bmp/parse", json={"codes": [{"dataBase64": latin1_b64(single_page())}]})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["plan"]["complete"] and data["resolvedNames"] == {PZN_A: "Statin Beispiel"}
    assert data["captureId"] is None
    bad = admin_client.post(f"{API}/bmp/parse", json={"codes": [{"text": "<MX/>"}]})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "bmp_wrong_root"


def test_bmp_incomplete_plan_has_no_capture(admin_client: TestClient, person: dict) -> None:
    body = {"codes": [{"text": multi_page(1)}], "personId": person["id"], "createCapture": True}
    response = admin_client.post(f"{API}/bmp/parse", json=body)
    assert response.status_code == 409 and response.json()["detail"]["missing"] == [2]
    complete = admin_client.post(
        f"{API}/bmp/parse", json={**body, "codes": [{"text": multi_page(1)}, {"text": multi_page(2)}]}
    )
    assert complete.status_code == 200 and complete.json()["captureId"]


def test_bmp_capture_review_and_apply(admin_client: TestClient) -> None:
    person = create_person(admin_client, "Jonas Beispiel", birthDate="1981-09-02")
    existing = create(
        admin_client, person["id"], name="Testpril Beispiel", schedule={"morning": "1/2", "unit": "Stück"}
    )
    admin_client.put(f"{API}/pzn/{PZN_A}", json={"name": "Statin Beispiel", "strength": "20 mg"})
    parsed = admin_client.post(
        f"{API}/bmp/parse",
        json={"codes": [{"text": single_page()}], "personId": person["id"], "createCapture": True},
    ).json()
    assert parsed["patientMatches"] is True
    capture = admin_client.get(f"/api/v1/capture/{parsed['captureId']}").json()
    assert capture["status"] == "review" and capture["kind"] == "medications.bmp" and capture["method"] == "barcode"
    items = capture["payload"]["items"]
    # existing medication with the same name -> update; PZN from cache -> name; unknown PZN -> name missing
    assert items[0]["action"] == "update" and items[0]["match_medication_id"] == existing["id"]
    assert items[1]["name"] == "Statin Beispiel" and items[1]["name_source"] == "pzn_cache"
    assert items[2]["name"] is None
    checks = capture["checks"]
    assert any(c["rule"] == "name_required" and c["item"] == "/items/2/name" and c["status"] == "fail" for c in checks)
    assert any(c["rule"] == "patient_matches" and c["status"] == "ok" for c in checks)
    assert any(c["rule"] == "pages_complete" and c["status"] == "ok" for c in checks)

    payload = capture["payload"]
    payload["items"][2]["name"] = "Insulin Beispiel"  # typed once by the user
    payload["items"][2]["name_source"] = "user"
    payload["items"][3]["include"] = False  # skip the weekly line
    updated = admin_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": payload}).json()
    assert not any(c["status"] == "fail" for c in updated["checks"])
    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert applied["status"] == "applied"
    assert {r["type"] for r in applied["appliedRefs"]} == {"medication"} and len(applied["appliedRefs"]) == 4

    meds = {
        m["name"]: m for m in admin_client.get(f"{API}/medications", params={"person_id": person["id"]}).json()["items"]
    }
    assert set(meds) == {"Testpril Beispiel", "Statin Beispiel", "Insulin Beispiel", "Schmerzmittel Beispiel"}
    testpril = admin_client.get(f"{API}/medications/{existing['id']}").json()
    assert testpril["schedule"]["label"] == "1-0-0-0" and testpril["schedule"]["validFrom"] == "2026-11-20"
    assert len(testpril["schedules"]) == 2 and testpril["instructions"] == "zum Frühstück"
    assert testpril["bmpInstance"] and testpril["source"] == "manual"  # updated, not re-created
    assert meds["Schmerzmittel Beispiel"]["asNeeded"] and meds["Schmerzmittel Beispiel"]["schedule"]["kind"] == "text"
    assert meds["Insulin Beispiel"]["schedule"]["unit"] == "IE"
    # the typed name is now known for the PZN
    assert admin_client.get(f"{API}/pzn/{PZN_B}").json()["name"] == "Insulin Beispiel"


def test_bmp_patient_mismatch_is_a_warning(admin_client: TestClient) -> None:
    other = create_person(admin_client, "Lina Anders", birthDate="2016-03-21")
    parsed = admin_client.post(
        f"{API}/bmp/parse", json={"codes": [{"text": single_page()}], "personId": other["id"], "createCapture": True}
    ).json()
    assert parsed["patientMatches"] is False
    capture = admin_client.get(f"/api/v1/capture/{parsed['captureId']}").json()
    assert any(c["rule"] == "patient_matches" and c["status"] == "warn" for c in capture["checks"])


def test_merge_names_from_plan_photo(admin_client: TestClient, person: dict) -> None:
    parsed = admin_client.post(
        f"{API}/bmp/parse", json={"codes": [{"text": single_page()}], "personId": person["id"], "createCapture": True}
    ).json()
    photo_items = [{"name": n} for n in ("Testpril Beispiel", "Foto-Statin", "Foto-Insulin", "Foto-Gelenk", "Schmerz")]
    photo_items[2]["pzn"] = PZN_B
    photo = admin_client.post(
        "/api/v1/capture",
        json={"personId": person["id"], "kind": "medications.plan_photo", "payload": {"items": photo_items}},
    ).json()
    merged = admin_client.post(
        f"{API}/bmp/merge-photo", json={"bmpCaptureId": parsed["captureId"], "photoCaptureId": photo["id"]}
    )
    assert merged.status_code == 200, merged.text
    names = [i["name"] for i in merged.json()["payload"]["items"]]
    assert names[1] == "Foto-Statin" and names[2] == "Foto-Insulin"
    assert admin_client.get(f"/api/v1/capture/{photo['id']}").json()["status"] == "discarded"


def test_plan_photo_capture_apply(admin_client: TestClient, person: dict) -> None:
    payload = {
        "printed_at": "2026-11-01",
        "items": [
            {"name": "Fotomittel Beispiel", "strength": "10 mg", "morning": "1", "evening": "1", "unit": "Stück"},
            {"name": "Bedarf Beispiel", "dosage_text": "bei Bedarf", "section_title": "Bedarfsmedikation"},
        ],
    }
    capture = admin_client.post(
        "/api/v1/capture", json={"personId": person["id"], "kind": "medications.plan_photo", "payload": payload}
    ).json()
    assert capture["status"] == "review"
    applied = admin_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    assert len(applied["appliedRefs"]) == 2
    meds = admin_client.get(f"{API}/medications", params={"person_id": person["id"]}).json()["items"]
    by_name = {m["name"]: m for m in meds}
    assert by_name["Fotomittel Beispiel"]["schedule"]["label"] == "1-0-1-0"
    assert by_name["Fotomittel Beispiel"]["source"] == "plan_photo"
    assert by_name["Bedarf Beispiel"]["asNeeded"]


# --- providers ---------------------------------------------------------------------------------------


def test_providers(admin_client: TestClient, person: dict) -> None:
    med = create(admin_client, person["id"], pzn=synthetic_pzn(7))
    pid = person["id"]

    timeline = admin_client.get("/api/v1/timeline", params={"person_id": pid}).json()["items"]
    ids = {e["id"] for e in timeline}
    assert f"medications:medication:{med['id']}:start" in ids
    assert any(e["kind"] == "dose_schedule" for e in timeline)

    ctx = {"module": "medications", "screen": "list", "personId": pid}
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    texts = [s["text"] for s in statements]
    assert "1 aktives Medikament erfasst." in texts
    assert any(x.startswith("Plan zuletzt geändert am") for x in texts)

    detail_ctx = {**ctx, "screen": "detail", "selection": {"type": "medication", "id": med["id"], "label": "x"}}
    detail = admin_client.post("/api/v1/thea/statements", json=detail_ctx).json()["statements"]
    assert detail[0]["text"] == "Testpril Beispiel: Schema 1-0-1-0 Stück seit 12.01.2026 [Q1]."
    assert detail[0]["sources"][0]["ref"]["type"] == "medication"
    for statement in statements + detail:  # hard boundary: no dosing advice words in rule statements
        assert not any(w in statement["text"].lower() for w in ("dosis", "einnehmen", "wechselwirkung", "nimm"))

    export = admin_client.get("/api/v1/export", params={"person_id": pid}).json()["modules"]["medications"]
    assert len(export["medications_medication"]) == 1 and len(export["medications_dose_schedule"]) == 1

    emergency = admin_client.get(f"/api/v1/summary/{pid}", params={"purpose": "emergency"}).json()["sections"]
    section = next(s for s in emergency if s["key"] == "medications")
    assert section["items"][0]["label"] == "Testpril Beispiel 5 mg" and section["items"][0]["value"] == "1-0-1-0 Stück"
    doctor = admin_client.get(f"/api/v1/summary/{pid}", params={"purpose": "doctor_visit"}).json()["sections"]
    assert any(s["key"] == "medications" for s in doctor)

    hits = admin_client.get("/api/v1/search", params={"q": "Testpril"}).json()["items"]
    assert any(h["type"] == "medication" and h["id"] == med["id"] for h in hits)

    note = admin_client.post("/api/v1/notes", json={"targetType": "medication", "targetId": med["id"], "text": "x"})
    assert note.status_code == 201 and note.json()["personId"] == pid


def test_thea_reach_from_linked_stock(admin_client: TestClient, person: dict) -> None:
    med = create(admin_client, person["id"])
    today = today_local()
    item = admin_client.post(
        "/api/v1/pharmacy/items",
        json={
            "personId": person["id"],
            "name": "Testpril Beispiel",
            "quantity": 20,
            "remaining": 20,
            "unit": "Tabletten",
            "medicationId": med["id"],
            "expiry": (today + timedelta(days=400)).isoformat(),
        },
    )
    assert item.status_code == 201, item.text
    reach = admin_client.get(f"{API}/medications/{med['id']}").json()["reach"]
    assert reach["status"] == "ok" and reach["days"] == 10
    assert reach["reachUntil"] == (today + timedelta(days=10)).isoformat()
    assert reach["reorderBy"] == (today + timedelta(days=3)).isoformat()
    ctx = {
        "module": "medications",
        "screen": "detail",
        "personId": person["id"],
        "selection": {"type": "medication", "id": med["id"]},
    }
    statements = admin_client.post("/api/v1/thea/statements", json=ctx).json()["statements"]
    reach_statement = next(s for s in statements if s["kind"] == "erinnerung")
    assert (
        "Reichweite laut Bestand bis" in reach_statement["text"] and reach_statement["sources"][0]["kind"] == "derived"
    )
    assert date.fromisoformat(reach["reachUntil"]) > today
