"""Capture schema ``labs.lab_report``: normalize, checks and apply with synthetic payloads."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.capture.contract import CaptureContext
from app.modules.labs.capture import LabReportPayload, LabReportSchema
from tests.helpers import make_pdf, upload

KIND = "labs.lab_report"


def cumulative_payload() -> dict:
    """A fictional cumulative report: three parameters x two collection dates (+ odd lines)."""
    rows = [
        ("Hämoglobin (Hb)", "g/dl", "12,0 - 16,0", {"12.03.26": "12,1", "02.01.26": "11,4 L"}),
        ("Leukozyten", "G/l", "4,0 - 10,0", {"12.03.26": "6,2", "02.01.26": "11.500"}),
        ("Neutrophile", "/nl", "1,8 - 7,7", {"12.03.26": "3,9"}),
        ("Neutrophile", "%", "40 - 75", {"12.03.26": "63"}),
        ("Glucose nüchtern", "mg/dl", "70 - 99", {"12.03.26": "<70"}),
        ("Eiweiß im Urin", "", "negativ", {"12.03.26": "++"}),
        ("TSH basal", "µU/ml", "0,4 - 4,0", {"12.03.26": "folgt"}),
        ("Synthetischer Spezialwert", "U/l", "m: 1-5 w: 1-4", {"12.03.26": "3"}),
        ("Natrium", "mmol/l", "135 - 145", {"12.03.26": "1420"}),
        ("Ferritin", "ng/ml", "15 - 150", {"12.03.26": "1.200"}),
    ]
    items = []
    for name, unit, ref, values in rows:
        for raw_date, value in values.items():
            items.append(
                {
                    "raw_name": name,
                    "raw_value": value,
                    "raw_unit": unit,
                    "raw_reference": ref,
                    "raw_date": raw_date,
                    "page_no": 1,
                }
            )
    return {"lab_name": "Synthetisches Labor GmbH", "reported_on": "2026-03-13", "items": items}


def checks_for(capture: dict, index: int) -> dict[str, str]:
    return {c["rule"]: c["status"] for c in capture["checks"] if c["item"] and c["item"].startswith(f"/items/{index}/")}


def test_normalize_and_checks(labs_client: TestClient, labs_person: dict) -> None:
    response = labs_client.post(
        "/api/v1/capture", json={"personId": labs_person["id"], "kind": KIND, "payload": cumulative_payload()}
    )
    assert response.status_code == 201, response.text
    capture = response.json()
    assert capture["status"] == "review" and capture["module"] == "labs"
    items = capture["payload"]["items"]
    by = {(i["raw_name"], i["raw_date"], i["raw_unit"]): (n, i) for n, i in enumerate(items)}

    n, hb = by[("Hämoglobin (Hb)", "12.03.26", "g/dl")]
    assert hb["code"] == "hb" and hb["value_num"] == 12.1 and hb["unit"] == "g/dL"
    assert hb["collected_on"] == "2026-03-12" and hb["ref_low"] == 12.0 and hb["ref_high"] == 16.0
    assert checks_for(capture, n) == {
        "mapped": "ok",
        "value_parsed": "ok",
        "unit_matches": "ok",
        "plausible": "ok",
        "reference_parsed": "ok",
        "date_not_future": "ok",
    }
    _, hb_old = by[("Hämoglobin (Hb)", "02.01.26", "g/dl")]
    assert hb_old["value_num"] == 11.4 and hb_old["flag"] == "L" and hb_old["collected_on"] == "2026-01-02"

    n, wbc = by[("Leukozyten", "02.01.26", "G/l")]
    assert wbc["code"] == "wbc" and wbc["unit"] == "10*9/L"  # case-sensitive G/l, not gram per litre
    assert wbc["value_num"] == 11.5 and wbc["ambiguous"] is False  # 11500 G/l is implausible -> decimal
    n, ferritin = by[("Ferritin", "12.03.26", "ng/ml")]
    assert ferritin["value_num"] == 1.2 and ferritin["ambiguous"] is True  # 1.2 and 1200 both plausible
    assert checks_for(capture, n)["number_ambiguous"] == "warn"

    _, neut_abs = by[("Neutrophile", "12.03.26", "/nl")]
    _, neut_pct = by[("Neutrophile", "12.03.26", "%")]
    assert neut_abs["code"] == "neut_abs" and neut_pct["code"] == "neut_pct"  # remapped by unit

    _, glucose = by[("Glucose nüchtern", "12.03.26", "mg/dl")]
    assert glucose["code"] == "glucose_fasting" and glucose["comparator"] == "<" and glucose["value_num"] == 70

    _, urine = by[("Eiweiß im Urin", "12.03.26", "")]
    assert urine["code"] == "urine_protein" and urine["value_text"] == "++" and urine["ref_text"] == "negativ"

    n, tsh = by[("TSH basal", "12.03.26", "µU/ml")]
    assert tsh["no_result"] is True and checks_for(capture, n)["value_parsed"] == "fail"

    n, unknown = by[("Synthetischer Spezialwert", "12.03.26", "U/l")]
    assert unknown["code"] is None
    assert checks_for(capture, n)["mapped"] == "warn" and checks_for(capture, n)["reference_parsed"] == "warn"

    n, sodium = by[("Natrium", "12.03.26", "mmol/l")]
    assert sodium["code"] == "sodium" and checks_for(capture, n)["plausible"] == "fail"


def test_apply_writes_observations(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    payload = cumulative_payload()
    capture = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": KIND, "payload": payload}).json()
    items = capture["payload"]["items"]
    for item in items:
        item["confirmed"] = item["code"] in ("hb", "wbc", "glucose_fasting", "urine_protein", "neut_abs", "neut_pct")
        if item["raw_name"] == "Natrium":
            item["include"] = False  # implausible line dropped by the reviewer
        if item["raw_name"] == "Synthetischer Spezialwert":
            item["code"], item["code_source"] = "ck", "user"  # mapping correction
    updated = labs_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": capture["payload"]})
    assert updated.status_code == 200, updated.text
    applied = labs_client.post(f"/api/v1/capture/{capture['id']}/apply")
    assert applied.status_code == 200, applied.text
    refs = applied.json()["appliedRefs"]
    assert refs[0]["type"] == "lab_report" and all(r["type"] == "observation" for r in refs[1:])
    # 12 items - "folgt" (no result) - Natrium (excluded) = 10 values
    assert len(refs) == 1 + 10

    values = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["items"]
    verified = [v for v in values if v["verifiedAt"]]
    pending = [v for v in values if not v["verifiedAt"]]
    assert len(verified) == 8 and {v["code"] for v in pending} == {"ck", "ferritin"}
    hb = next(v for v in values if v["code"] == "hb" and v["collectedOn"] == "2026-03-12")
    assert hb["rawName"] == "Hämoglobin (Hb)" and hb["rawValue"] == "12,1" and hb["rawUnit"] == "g/dl"
    assert hb["labName"] == "Synthetisches Labor GmbH" and hb["source"] == "manual" and hb["pageNo"] == 1
    assert hb["checks"] and all(c["item"].startswith("/items/") for c in hb["checks"])
    wbc = next(v for v in values if v["code"] == "wbc" and v["collectedOn"] == "2026-01-02")
    assert wbc["valueCanonical"] == 11.5 and wbc["out"] == "H"

    report = labs_client.get(f"/api/v1/labs/reports/{refs[0]['id']}").json()
    assert report["dates"] == ["2026-01-02", "2026-03-12"] and report["unverifiedCount"] == 2
    assert report["reportedAt"] == "2026-03-13"

    # mapping correction became an alias -> next capture maps automatically
    again = labs_client.post("/api/v1/capture", json={"personId": pid, "kind": KIND, "payload": payload}).json()
    special = next(i for i in again["payload"]["items"] if i["raw_name"] == "Synthetischer Spezialwert")
    assert special["code"] == "ck" and special["code_source"] == "catalog"
    dup_checks = [c for c in again["checks"] if c["rule"] == "duplicate"]
    assert dup_checks and all(c["status"] == "warn" for c in dup_checks)

    # applying the same report again creates no duplicate values
    for item in again["payload"]["items"]:
        item["confirmed"] = True
    labs_client.put(f"/api/v1/capture/{again['id']}/payload", json={"payload": again["payload"]})
    labs_client.post(f"/api/v1/capture/{again['id']}/apply")
    total = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["total"]
    assert total == 11  # only the previously excluded Natrium line is new


def test_apply_with_document(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    document = upload(labs_client, pid, make_pdf([["Synthetisches Labor", "Hämoglobin 14,2 g/dl 12,0 - 16,0"]]))
    doc_id = document["document"]["id"] if "document" in document else document["id"]
    payload = {
        "items": [
            {
                "raw_name": "Hämoglobin",
                "raw_value": "14,2",
                "raw_unit": "g/dl",
                "raw_reference": "12,0 - 16,0",
                "raw_date": "01.02.2026",
                "confirmed": True,
            },
            {"raw_name": "Hämatokrit", "raw_value": "44", "raw_unit": "%", "raw_date": "01.02.2026", "confirmed": True},
        ]
    }
    capture = labs_client.post(
        "/api/v1/capture", json={"personId": pid, "kind": KIND, "payload": payload, "documentId": doc_id}
    ).json()
    verbatim = {c["item"]: c["status"] for c in capture["checks"] if c["rule"] == "value_in_text"}
    # text extraction runs as a job; without it there is no text -> no verbatim checks, with it hb is found
    assert all(status in ("ok", "warn") for status in verbatim.values())
    applied = labs_client.post(f"/api/v1/capture/{capture['id']}/apply").json()
    values = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["items"]
    assert {v["source"] for v in values} == {"document"} and all(v["documentId"] == doc_id for v in values)
    report = labs_client.get(f"/api/v1/labs/reports/{applied['appliedRefs'][0]['id']}").json()
    assert report["documentId"] == doc_id and report["source"] == "document"


def test_verbatim_check_with_text(labs_app: FastAPI, labs_client: TestClient, labs_person: dict, run_jobs) -> None:
    pid = labs_person["id"]
    document = upload(labs_client, pid, make_pdf([["Synthetisches Labor", "Hämoglobin 14,2 g/dl 12,0 - 16,0"]]))
    doc_id = document["document"]["id"] if "document" in document else document["id"]
    run_jobs(labs_app)
    payload = {
        "items": [
            {"raw_name": "Hämoglobin", "raw_value": "14,2", "raw_unit": "g/dl", "raw_date": "01.02.2026"},
            {"raw_name": "Hämoglobin", "raw_value": "15,9", "raw_unit": "g/dl", "raw_date": "01.03.2026"},
        ]
    }
    capture = labs_client.post(
        "/api/v1/capture", json={"personId": pid, "kind": KIND, "payload": payload, "documentId": doc_id}
    ).json()
    verbatim = {c["item"]: c["status"] for c in capture["checks"] if c["rule"] == "value_in_text"}
    # only printed fields are checked (core check with page/bbox evidence) - never codes, units or "document"
    assert {item.rsplit("/", 1)[-1] for item in verbatim} <= {"raw_name", "raw_value", "raw_unit", "raw_date"}
    assert verbatim["/items/0/raw_value"] == "ok" and verbatim["/items/1/raw_value"] == "warn"
    assert verbatim["/items/0/raw_name"] == "ok" and verbatim["/items/0/raw_unit"] == "ok"
    evidence = next(c for c in capture["checks"] if c["item"] == "/items/0/raw_value" and c["rule"] == "value_in_text")
    assert evidence["pageNo"] == 1


def test_schema_contract_without_session() -> None:
    schema = LabReportSchema()
    assert schema.kind == KIND and "lab_report" in schema.document_kinds
    extraction = str(schema.json_schema())
    assert "raw_value" in extraction and "confirmed" not in extraction and "code_source" not in extraction
    ctx = CaptureContext(person_id="p")
    assert "Erfinde nichts" in schema.prompt(ctx)
    payload = LabReportPayload.model_validate({"items": [{"raw_name": "Hb", "raw_value": "12"}]})
    assert schema.normalize(payload, ctx) == payload  # no session: unchanged, never invents
    checks = schema.checks(payload, ctx)
    assert any(c.rule == "mapped" and c.status == "warn" for c in checks)


def test_future_date_and_empty_payload(labs_client: TestClient, labs_person: dict) -> None:
    payload = {"items": [{"raw_name": "Hb", "raw_value": "12", "raw_unit": "g/dl", "collected_on": "2099-01-01"}]}
    capture = labs_client.post(
        "/api/v1/capture", json={"personId": labs_person["id"], "kind": KIND, "payload": payload}
    ).json()
    assert any(c["rule"] == "date_not_future" and c["status"] == "fail" for c in capture["checks"])
    empty = labs_client.post(
        "/api/v1/capture", json={"personId": labs_person["id"], "kind": KIND, "payload": {"items": []}}
    ).json()
    assert empty["checks"][0]["rule"] == "items_present" and empty["checks"][0]["status"] == "fail"
