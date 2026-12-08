"""Labs API: manual entry, matrix, series, compare, latest, values, reports, CSV export, person access."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.modules.labs.tests.helpers import add_entry


def test_reference_status_precedes_unit_rounding(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    report = add_entry(labs_client, pid, "2026-03-12", [("glucose", "100", "mg/dl", "< 100,1")])
    assert report["values"][0]["referenceStatus"] == "within"
    params = {"person_id": pid, "unit_system": "si"}
    matrix = labs_client.get("/api/v1/labs/matrix", params=params).json()
    series = labs_client.get("/api/v1/labs/series", params={**params, "code": "glucose"}).json()
    for result in (matrix["rows"][0]["cells"][0], series["points"][0]):
        assert result["converted"] and result["valueNum"] == result["refHigh"]
        assert result["refComparator"] == "<"
        assert result["referenceStatus"] == "within" and result["out"] is None


def test_catalog_endpoint(labs_client: TestClient) -> None:
    data = labs_client.get("/api/v1/labs/catalog").json()
    ids = {c["id"] for c in data["codes"]}
    assert {"hb", "hba1c", "tsh", "ldl", "crp"} <= ids
    glucose = next(c for c in data["codes"] if c["id"] == "glucose")
    assert glucose["conventionalUnit"] == "mg/dL" and glucose["siUnit"] == "mmol/L"
    assert data["panels"][0]["id"] == "blutbild"
    marker = next(m for m in data["markers"] if m["id"] == "tg_hdl_ratio")
    assert marker["formula"] == "triglycerides / hdl" and marker["reference"]


def test_manual_entry_and_matrix(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    report = add_entry(
        labs_client,
        pid,
        "2026-03-12",
        [
            ("hb", "13,1", "g/dl", "12,0 - 16,0"),
            ("glucose", "<70", "mg/dl", "70 - 99"),
            ("crp", "negativ", None, "negativ"),
            ("triglycerides", "180", "mg/dl", "< 150"),
            ("hdl", "45", "mg/dl", "> 40"),
        ],
    )
    assert report["valueCount"] == 5 and report["unverifiedCount"] == 0
    values = {v["code"]: v for v in report["values"]}
    assert values["hb"]["valueNum"] == pytest.approx(13.1) and values["hb"]["unit"] == "g/dL"
    assert values["hb"]["refLow"] == 12.0 and values["hb"]["refHigh"] == 16.0
    assert values["glucose"]["comparator"] == "<" and values["glucose"]["out"] == "L"
    assert values["crp"]["valueText"] == "negativ"
    assert values["triglycerides"]["out"] == "H"
    assert values["hb"]["verifiedAt"] is not None and values["hb"]["source"] == "manual"
    assert values["hb"]["rawValue"] == "13,1"

    add_entry(labs_client, pid, "2025-09-01", [("hb", "8,4", "mmol/l", "7,4 - 9,9")])
    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid}).json()
    assert [d["date"] for d in matrix["dates"]] == ["2025-09-01", "2026-03-12"]
    hb_row = next(r for r in matrix["rows"] if r["key"] == "hb")
    assert hb_row["unit"] == "g/dL" and hb_row["panel"] == "blutbild"
    first = hb_row["cells"][0]
    assert first["converted"] is True and first["valueNum"] == pytest.approx(13.5, abs=0.05)
    assert first["refLow"] == pytest.approx(11.9, abs=0.05)
    derived = next(r for r in matrix["rows"] if r["key"] == "derived:tg_hdl_ratio")
    assert derived["kind"] == "derived" and derived["cells"][0]["valueNum"] == 4.0
    assert len(derived["cells"][0]["inputIds"]) == 2
    panels = {p["id"]: p["count"] for p in matrix["panels"]}
    assert panels["blutbild"] == 1 and panels["derived"] >= 1

    filtered = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid, "panel": "blutbild"}).json()
    assert [r["key"] for r in filtered["rows"]] == ["hb"]

    si = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid, "unit_system": "si"}).json()
    hb_si = next(r for r in si["rows"] if r["key"] == "hb")
    assert hb_si["unit"] == "mmol/L" and hb_si["cells"][0]["valueNum"] == pytest.approx(8.4)


def test_entry_validation(labs_client: TestClient, labs_person: dict) -> None:
    body = {"personId": labs_person["id"], "collectedOn": "2026-01-01", "items": [{"code": "nope", "value": "1"}]}
    response = labs_client.post("/api/v1/labs/entries", json=body)
    assert response.status_code == 400 and response.json()["detail"]["code"] == "unknown_code"
    body["items"] = [{"code": "hb", "value": "folgt"}]
    response = labs_client.post("/api/v1/labs/entries", json=body)
    assert response.status_code == 400 and response.json()["detail"]["code"] == "invalid_value"


def test_series_and_unit_switch(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2024-02-01", [("glucose", "90", "mg/dl", "70 - 99")])
    add_entry(labs_client, pid, "2025-02-01", [("glucose", "6,1", "mmol/l", "3,9 - 5,5")])
    add_entry(labs_client, pid, "2026-02-01", [("hba1c", "42", "mmol/mol", "20 - 42")])
    series = labs_client.get("/api/v1/labs/series", params={"person_id": pid, "code": "glucose"}).json()
    assert series["unit"] == "mg/dL" and series["availableSystems"] == ["conventional", "si"]
    assert [round(p["valueNum"]) for p in series["points"]] == [90, 110]
    assert series["points"][1]["converted"] is True and series["points"][1]["out"] == "H"
    assert series["points"][1]["rawValue"] == "6,1"
    si = labs_client.get("/api/v1/labs/series", params={"person_id": pid, "code": "glucose", "unit_system": "si"})
    assert si.json()["unit"] == "mmol/L" and si.json()["points"][0]["valueNum"] == pytest.approx(5.0, abs=0.01)
    hba1c = labs_client.get("/api/v1/labs/series", params={"person_id": pid, "code": "hba1c"}).json()
    assert hba1c["unit"] == "%" and hba1c["points"][0]["valueNum"] == pytest.approx(5.99, abs=0.02)
    # user preference is the default
    labs_client.put("/api/v1/settings/user", json={"values": {"labs.unit_system": "si"}})
    default = labs_client.get("/api/v1/labs/series", params={"person_id": pid, "code": "glucose"}).json()
    assert default["unitSystem"] == "si"
    assert labs_client.get("/api/v1/labs/series", params={"person_id": pid, "code": "nope"}).status_code == 404


def test_compare_latest_stats(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2025-06-01", [("hb", "13,0", "g/dl", None), ("tsh", "2,1", "mU/l", "0,4 - 4,0")])
    add_entry(labs_client, pid, "2026-06-01", [("hb", "13,6", "g/dl", None), ("ferritin", "40", "ng/ml", None)])
    compare = labs_client.get("/api/v1/labs/compare", params={"person_id": pid}).json()
    assert compare["dateA"] == "2025-06-01" and compare["dateB"] == "2026-06-01"
    rows = {r["key"]: r for r in compare["rows"]}
    assert rows["hb"]["delta"] == pytest.approx(0.6)
    assert rows["tsh"]["b"] is None and rows["ferritin"]["a"] is None
    latest = labs_client.get("/api/v1/labs/latest", params={"person_id": pid}).json()
    assert latest["date"] == "2026-06-01" and {v["code"] for v in latest["values"]} == {"hb", "ferritin"}
    stats = labs_client.get("/api/v1/labs/stats", params={"person_id": pid}).json()
    assert stats == {
        "reports": 2,
        "values": 4,
        "unverified": 0,
        "codes": 3,
        "firstDate": "2025-06-01",
        "lastDate": "2026-06-01",
    }


def test_value_corrections_keep_raw(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    report = add_entry(labs_client, pid, "2026-01-10", [("hb", "13,1", "g/dl", "12 - 16")])
    value = report["values"][0]
    patched = labs_client.patch(
        f"/api/v1/labs/values/{value['id']}", json={"value": "13,8", "reference": "12,5 - 16,5", "note": "korrigiert"}
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()
    assert data["valueNum"] == pytest.approx(13.8) and data["refLow"] == 12.5 and data["note"] == "korrigiert"
    assert data["rawValue"] == "13,1" and data["rawReference"] == "12 - 16"
    unverified = labs_client.patch(f"/api/v1/labs/values/{value['id']}", json={"verified": False}).json()
    assert unverified["verifiedAt"] is None
    listed = labs_client.get("/api/v1/labs/values", params={"person_id": pid, "verified": False}).json()
    assert listed["total"] == 1
    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid}).json()
    assert matrix["rows"] == [] and matrix["unverifiedCount"] == 1  # unverified never in the matrix
    verified = labs_client.post("/api/v1/labs/values/verify", json={"ids": [value["id"]]}).json()
    assert verified == {"verified": 1}
    assert labs_client.patch(f"/api/v1/labs/values/{value['id']}", json={"code": "nope"}).status_code == 400
    moved = labs_client.patch(f"/api/v1/labs/values/{value['id']}", json={"collectedOn": "2026-01-11"}).json()
    assert moved["collectedOn"] == "2026-01-11"
    assert labs_client.delete(f"/api/v1/labs/values/{value['id']}").status_code == 204
    assert labs_client.get(f"/api/v1/labs/values/{value['id']}").status_code == 404


def test_code_correction_learns_alias(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    payload = {
        "source": "parser",
        "items": [
            {
                "raw_name": "Synthetikwert XY",
                "raw_value": "4,2",
                "raw_unit": "mmol/l",
                "collected_on": "2026-02-02",
                "confirmed": True,
            }
        ],
    }
    capture = labs_client.post(
        "/api/v1/capture", json={"personId": pid, "kind": "labs.lab_report", "payload": payload}
    ).json()
    labs_client.post(f"/api/v1/capture/{capture['id']}/apply")
    value = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["items"][0]
    assert value["code"] is None and value["name"] == "Synthetikwert XY"
    fixed = labs_client.patch(f"/api/v1/labs/values/{value['id']}", json={"code": "potassium"}).json()
    assert fixed["code"] == "potassium" and fixed["unit"] == "mmol/L" and fixed["valueCanonical"] == 4.2
    preview = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": "labs.lab_report", "payload": payload})
    assert preview.json()["payload"]["items"][0]["code"] == "potassium"  # learned alias


def test_reports_crud(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    report = add_entry(labs_client, pid, "2026-04-04", [("hb", "13", "g/dl", None), ("plt", "250", "Tsd/µl", None)])
    listed = labs_client.get("/api/v1/labs/reports", params={"person_id": pid}).json()
    assert listed["total"] == 1 and listed["items"][0]["dates"] == ["2026-04-04"]
    patched = labs_client.patch(
        f"/api/v1/labs/reports/{report['id']}", json={"labName": "Labor Nord", "title": "Check"}
    )
    assert patched.json()["labName"] == "Labor Nord"
    assert all(v["labName"] == "Labor Nord" for v in patched.json()["values"])
    bad = labs_client.patch(f"/api/v1/labs/reports/{report['id']}", json={"providerId": "0" * 32})
    assert bad.status_code == 400
    assert labs_client.delete(f"/api/v1/labs/reports/{report['id']}").status_code == 204
    assert labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["total"] == 0
    assert labs_client.get(f"/api/v1/labs/reports/{report['id']}").status_code == 404


def test_export_csv_roundtrip_format(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    add_entry(
        labs_client, pid, "2026-03-12", [("hb", "13,1", "g/dl", "12,0 - 16,0"), ("glucose", "<70", "mg/dl", None)]
    )
    response = labs_client.get("/api/v1/labs/export.csv", params={"person_id": pid})
    assert response.status_code == 200 and "text/csv" in response.headers["content-type"]
    text = response.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0] == "Parameter;Einheit;Normbereich;Wert_12.03.2026"
    assert "Hämoglobin;g/dL;12,0 - 16,0;13,1" in lines
    assert any(line.startswith("Glukose;mg/dL;;<70") for line in lines)


def test_member_access(
    labs_client: TestClient, labs_person: dict, labs_member: TestClient, labs_grant: Callable[[str, str], None]
) -> None:
    pid = labs_person["id"]
    report = add_entry(labs_client, pid, "2026-03-12", [("hb", "13,1", "g/dl", None)])
    for path in ("/api/v1/labs/matrix", "/api/v1/labs/values", "/api/v1/labs/reports", "/api/v1/labs/latest"):
        response = labs_member.get(path, params={"person_id": pid})
        assert response.status_code == 403, path
        assert response.json()["detail"]["code"] == "person_access_denied"
    assert labs_member.get(f"/api/v1/labs/reports/{report['id']}").status_code == 403
    entry = {"personId": pid, "collectedOn": "2026-03-13", "items": [{"code": "hb", "value": "12"}]}
    assert labs_member.post("/api/v1/labs/entries", json=entry).status_code == 403
    labs_grant(pid, "read")
    assert labs_member.get("/api/v1/labs/matrix", params={"person_id": pid}).status_code == 200
    assert labs_member.post("/api/v1/labs/entries", json=entry).status_code == 403  # read only
    value_id = report["values"][0]["id"]
    assert labs_member.patch(f"/api/v1/labs/values/{value_id}", json={"note": "x"}).status_code == 403
    assert labs_member.post("/api/v1/labs/values/verify", json={"ids": [value_id]}).status_code == 403
    assert labs_member.delete(f"/api/v1/labs/reports/{report['id']}").status_code == 403
