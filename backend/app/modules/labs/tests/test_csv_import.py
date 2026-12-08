"""CSV import: Labor-CSV format, generic long/wide tables with column mapping (synthetic files only)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.modules.labs.csv_import import CsvError, build_payload, detect_mapping, parse_csv, sniff_delimiter
from app.modules.labs.tests.helpers import add_entry

BLOODWORK = (
    "Parameter;Einheit;Normbereich;Wert_12.03.2026;Wert_02.01.2026;Status;Analyse_Internet;"
    "Analyse_Verknuepfung;Empfehlung\n"
    "HB;g/dl;12.0-16.0;13,4;12,9;NORMAL;KI-Text;KI-Text;KI-Text\n"
    "LEUKO;Tsd/µl;4.0-10.0;6,1;;NORMAL;;;\n"
    "LDL;mg/dl;bis 129;142;151;ERHOEHT;KI-Text;;Synthetische Empfehlung\n"
    "NEUTR;%;40-75;58;;NORMAL;;;\n"
    "GLU;mg/dl;70-99;<70;;ERNIEDRIGT;;;\n"
    "Unbekannter Synthetikwert;U/l;1-5;3;;NORMAL;;;\n"
)


def test_detect_bloodwork_format() -> None:
    parsed = parse_csv(BLOODWORK.encode("utf-8"))
    assert parsed.format == "bloodwork" and parsed.delimiter == ";"
    assert parsed.mapping is not None and parsed.mapping.name == "Parameter"
    assert parsed.mapping.unit == "Einheit" and parsed.mapping.reference == "Normbereich"
    assert [d.isoformat() for d in parsed.mapping.value_columns.values()] == ["2026-03-12", "2026-01-02"]
    assert set(parsed.ignored) == {"Status", "Analyse_Internet", "Analyse_Verknuepfung", "Empfehlung"}
    payload, warnings = build_payload(parsed, parsed.mapping)
    assert warnings == []
    assert len(payload.items) == 8  # empty cells skipped
    assert payload.source == "csv" and payload.source_key
    texts = json.dumps(payload.model_dump(mode="json"), ensure_ascii=False)
    assert "KI-Text" not in texts and "Empfehlung" not in texts and "ERHOEHT" not in texts


def test_encodings_and_delimiters() -> None:
    cp1252 = "Parameter;Einheit;Wert_01.02.2026\nHämoglobin;g/dl;13,0\n".encode("cp1252")
    parsed = parse_csv(cp1252)
    assert parsed.encoding == "cp1252" and parsed.rows[0][0] == "Hämoglobin"
    assert sniff_delimiter("a,b,c\n1,2,3") == ","
    assert sniff_delimiter("a\tb\n") == "\t"
    with pytest.raises(CsvError):
        parse_csv(b"")


def test_generic_long_format_mapping() -> None:
    text = (
        "Datum,Test,Ergebnis,Einheit,Referenz,Flag\n"
        "2026-02-01,Kalium,4.1,mmol/l,3.5-5.1,\n"
        "01.02.2026,CRP,12.0,mg/l,<5,H\n"
    )
    parsed = parse_csv(text.encode())
    assert parsed.format == "long"
    assert parsed.mapping is not None and parsed.mapping.value == "Ergebnis" and parsed.mapping.date == "Datum"
    payload, _ = build_payload(parsed, parsed.mapping)
    assert [i.collected_on.isoformat() for i in payload.items if i.collected_on] == ["2026-02-01", "2026-02-01"]
    assert payload.items[1].raw_flag == "H"


def test_detect_unknown_and_errors() -> None:
    fmt, mapping, _ = detect_mapping(["Name", "Irgendwas"])
    assert fmt == "unknown" and mapping is not None and mapping.name == "Name"
    parsed = parse_csv(b"Name;Irgendwas\nHb;1\n")
    with pytest.raises(CsvError) as exc:
        build_payload(parsed, parsed.mapping)  # type: ignore[arg-type]
    assert exc.value.code == "no_value_column"


def post_csv(client: TestClient, person_id: str, text: str, **form: str):
    return client.post(
        "/api/v1/labs/import/csv",
        data={"person_id": person_id, **form},
        files={"file": ("befund.csv", text.encode("utf-8"), "text/csv")},
    )


def test_preview_capture_apply(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    preview = post_csv(labs_client, pid, BLOODWORK, lab_name="Synthetisches Labor")
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["format"] == "bloodwork" and data["dates"] == ["2026-01-02", "2026-03-12"]
    items = data["payload"]["items"]
    codes = {i["raw_name"]: i["code"] for i in items}
    assert codes["HB"] == "hb" and codes["LEUKO"] == "wbc" and codes["LDL"] == "ldl" and codes["GLU"] == "glucose"
    assert codes["NEUTR"] == "neut_pct" and codes["Unbekannter Synthetikwert"] is None
    ldl = next(i for i in items if i["raw_name"] == "LDL" and i["collected_on"] == "2026-03-12")
    assert ldl["ref_high"] == 129 and ldl["ref_low"] is None and ldl["value_num"] == 142
    assert any(c["rule"] == "mapped" and c["status"] == "warn" for c in data["checks"])
    # nothing stored by a preview
    assert labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["total"] == 0

    created = post_csv(labs_client, pid, BLOODWORK, mode="capture", lab_name="Synthetisches Labor")
    assert created.status_code == 200, created.text
    result = created.json()
    assert result["status"] == "review" and result["itemCount"] == 8
    capture = labs_client.get(f"/api/v1/capture/{result['captureId']}").json()
    assert capture["kind"] == "labs.lab_report" and capture["method"] == "parser"
    for item in capture["payload"]["items"]:
        item["confirmed"] = item["code"] is not None
    labs_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": capture["payload"]})
    applied = labs_client.post(f"/api/v1/capture/{capture['id']}/apply")
    assert applied.status_code == 200, applied.text
    values = labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["items"]
    assert len(values) == 8 and {v["source"] for v in values} == {"csv"}
    assert sum(1 for v in values if v["verifiedAt"] is None) == 1  # the unmapped line stays unverified
    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid}).json()
    ldl_row = next(r for r in matrix["rows"] if r["key"] == "ldl")
    assert [c["out"] for c in ldl_row["cells"]] == ["H", "H"]
    reports = labs_client.get("/api/v1/labs/reports", params={"person_id": pid}).json()["items"]
    assert reports[0]["source"] == "csv" and reports[0]["labName"] == "Synthetisches Labor"

    # importing the same file again: all values are duplicates
    again = post_csv(labs_client, pid, BLOODWORK, mode="capture").json()
    capture2 = labs_client.get(f"/api/v1/capture/{again['captureId']}").json()
    assert sum(1 for c in capture2["checks"] if c["rule"] == "duplicate") == 7
    labs_client.post(f"/api/v1/capture/{again['captureId']}/apply")
    assert labs_client.get("/api/v1/labs/values", params={"person_id": pid}).json()["total"] == 8


def test_unmapped_rows_form_the_last_matrix_group(labs_client: TestClient, labs_person: dict) -> None:
    """Confirmed lines without a catalog code get their own final group (after the derived markers)."""
    pid = labs_person["id"]
    created = post_csv(labs_client, pid, BLOODWORK, mode="capture", lab_name="Synthetisches Labor").json()
    capture = labs_client.get(f"/api/v1/capture/{created['captureId']}").json()
    for item in capture["payload"]["items"]:
        item["confirmed"] = True
    labs_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": capture["payload"]})
    assert labs_client.post(f"/api/v1/capture/{capture['id']}/apply").status_code == 200
    add_entry(labs_client, pid, "2026-03-12", [("ck", "120", "U/l", "< 190"), ("psa", "0,8", "ng/ml", "< 4")])

    matrix = labs_client.get("/api/v1/labs/matrix", params={"person_id": pid}).json()
    rows = matrix["rows"]
    unmapped = [r for r in rows if r["kind"] == "unmapped"]
    assert [r["name"] for r in unmapped] == ["Unbekannter Synthetikwert"]
    assert unmapped[0]["panel"] == "unmapped" and rows[-1]["key"] == unmapped[0]["key"]
    assert matrix["panels"][-1]["id"] == "unmapped"
    panel = {r["key"]: r["panel"] for r in rows}
    assert panel["ck"] == "herz" and panel["psa"] == "tumormarker"
    order = [p["id"] for p in matrix["panels"]]
    assert order.index("blutbild") < order.index("herz") < order.index("lipide") < order.index("tumormarker")


def test_custom_mapping_and_errors(labs_client: TestClient, labs_person: dict) -> None:
    pid = labs_person["id"]
    text = "Analyt;Zahl;Einh.\nKalium;4,4;mmol/l\nNatrium;140;mmol/l\n"
    preview = post_csv(labs_client, pid, text).json()
    assert preview["format"] == "unknown" and preview["warnings"] == ["mapping_required"]
    mapping = {"name": "Analyt", "value": "Zahl", "unit": "Einh.", "defaultDate": "2026-05-05"}
    preview = post_csv(labs_client, pid, text, mapping=json.dumps(mapping)).json()
    items = preview["payload"]["items"]
    assert [i["code"] for i in items] == ["potassium", "sodium"]
    assert all(i["collected_on"] == "2026-05-05" for i in items)
    bad = post_csv(labs_client, pid, text, mapping=json.dumps({"name": "Fehlt", "value": "Zahl"}))
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "unknown_column"
    invalid = post_csv(labs_client, pid, text, mapping="{kein json")
    assert invalid.status_code == 400 and invalid.json()["detail"]["code"] == "invalid_mapping"
    no_value = post_csv(labs_client, pid, text, mode="capture")
    assert no_value.status_code == 400 and no_value.json()["detail"]["code"] == "no_value_column"
    assert post_csv(labs_client, pid, text, mode="other").status_code == 400


def test_import_requires_write_access(
    labs_client: TestClient, labs_person: dict, labs_member: TestClient, labs_grant
) -> None:
    pid = labs_person["id"]
    assert post_csv(labs_member, pid, BLOODWORK).status_code == 403
    labs_grant(pid, "read")
    assert post_csv(labs_member, pid, BLOODWORK).status_code == 200  # preview is read-only
    assert post_csv(labs_member, pid, BLOODWORK, mode="capture").status_code == 403
