"""XLSX/CSV import: both blood-pressure layouts (generated with openpyxl), generic CSV mapping, preview,
dedupe and undo. Synthetic data only."""

from __future__ import annotations

import io
import json
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.modules.vitals import tabular

FORMAT_A = ["Datum", "Uhrzeit", "Systolisch (mmHg)", "Diastolisch (mmHg)", "Puls (1/min)", "Notiz"]
FORMAT_B = ["Datum", "Morgens Sys", "Morgens Dia", "Morgens Puls", "Abends Sys", "Abends Dia", "Abends Puls"]
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def xlsx(
    header: list[str], rows: list[list[object]], *, title: str = "Messwerte", preamble: tuple[list[object], ...] = ()
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = title
    for line in preamble:
        sheet.append(line)
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def format_a() -> bytes:
    return xlsx(
        FORMAT_A,
        [
            [date(2026, 11, 2), time(7, 45), 128, 84, 66, "nach dem Aufstehen"],
            [date(2026, 11, 2), time(21, 10), 122, 79, 71, None],
            ["03.11.2026", "08:05", "131", "86", "", "Kopfweh (synthetisch)"],
            [date(2026, 11, 3), time(20, 30), 1250, 80, 60, "Tippfehler"],
            [None, None, None, None, None, None],
            [date(2026, 11, 4), time(7, 50), 125, None, 64, None],
        ],
        preamble=(["Export Blutdruckmessgerät (synthetisch)"], []),
    )


def format_b() -> bytes:
    return xlsx(
        FORMAT_B,
        [
            [date(2026, 11, 2), 130, 85, 68, 124, 80, 72],
            [date(2026, 11, 3), 127, 83, 65, None, None, None],
            [datetime(2026, 11, 4), 133, 88, 70, 126, 81, 69],
        ],
        title="Tagebuch",
    )


def _post(client: TestClient, path: str, person_id: str, data: bytes, filename: str, options: dict | None = None):
    form = {"person_id": person_id}
    if options is not None:
        form["options"] = json.dumps(options)
    mime = "text/csv" if filename.endswith(".csv") else XLSX_MIME
    return client.post(f"/api/v1/vitals/import/{path}", data=form, files={"file": (filename, data, mime)})


def test_format_a_device_export(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    preview = _post(client, "preview", pid, format_a(), "geraet.xlsx")
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["layout"] == "device" and body["headerRow"] == 2 and body["fileFormat"] == "xlsx"
    assert body["headers"][:3] == ["Datum", "Uhrzeit", "Systolisch (mmHg)"]
    fields = [c["field"] for c in body["options"]["columns"]]
    assert fields == ["date", "time", "systolic", "diastolic", "pulse", "note"]
    assert body["counts"] == {"new": 3, "duplicate": 0, "error": 2, "total": 5}
    rows = body["rows"]
    assert rows[0]["type"] == "bp" and rows[0]["values"] == {"systolic": 128, "diastolic": 84, "pulse": 66}
    assert rows[0]["at"] == "2026-11-02T06:45:00Z"  # 07:45 Europe/Berlin (CET)
    assert rows[0]["note"] == "nach dem Aufstehen" and rows[0]["row"] == 4
    assert rows[2]["values"] == {"systolic": 131, "diastolic": 86} and rows[2]["at"] == "2026-11-03T07:05:00Z"
    assert rows[3]["status"] == "error" and rows[3]["errors"] == ["implausible_value:systolic"]
    assert rows[4]["errors"] == ["missing:diastolic"]

    committed = _post(client, "commit", pid, format_a(), "geraet.xlsx", body["options"])
    assert committed.status_code == 201, committed.text
    record = committed.json()
    assert (record["createdCount"], record["duplicateCount"], record["rejectedCount"]) == (3, 0, 2)
    assert record["layout"] == "device" and record["kind"] == "table"
    listed = client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "bp"}).json()
    assert listed["total"] == 3
    first = next(m for m in listed["items"] if m["note"] == "nach dem Aufstehen")
    assert first["source"] == "csv" and first["importId"] == record["id"] and first["context"]["row"] == 4

    # importing the same file again only finds duplicates
    again = _post(client, "preview", pid, format_a(), "geraet.xlsx").json()
    assert again["counts"]["new"] == 0 and again["counts"]["duplicate"] == 3
    assert again["rows"][0]["duplicateOf"] == first["id"] or again["rows"][1]["duplicateOf"]
    second = _post(client, "commit", pid, format_a(), "geraet.xlsx").json()
    assert second["createdCount"] == 0 and second["duplicateCount"] == 3

    # undo: delete the first import including its measurements
    assert (
        client.delete(f"/api/v1/vitals/imports/{record['id']}", params={"delete_measurements": "true"}).status_code
        == 204
    )
    assert client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "bp"}).json()["total"] == 0
    assert client.get("/api/v1/vitals/imports", params={"person_id": pid}).json()["total"] == 1


def test_format_b_diary_with_slots(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    body = _post(client, "preview", pid, format_b(), "tagebuch.xlsx").json()
    assert body["layout"] == "diary" and body["sheet"] == "Tagebuch"
    slots = [(c["field"], c["slot"]) for c in body["options"]["columns"]]
    assert slots[1:4] == [("systolic", "morning"), ("diastolic", "morning"), ("pulse", "morning")]
    assert slots[4] == ("systolic", "evening")
    assert body["counts"]["new"] == 5 and body["counts"]["error"] == 0
    times = sorted({r["at"][11:16] for r in body["rows"]})
    assert times == ["07:00", "19:00"]  # 08:00 and 20:00 Europe/Berlin in November
    assert all(r["values"].get("pulse") for r in body["rows"])

    options = body["options"] | {"slotTimes": {"morning": "06:30", "evening": "22:15"}, "timezone": "UTC"}
    custom = _post(client, "preview", pid, format_b(), "tagebuch.xlsx", options).json()
    assert sorted({r["at"][11:16] for r in custom["rows"]}) == ["06:30", "22:15"]
    committed = _post(client, "commit", pid, format_b(), "tagebuch.xlsx", options).json()
    assert committed["createdCount"] == 5 and committed["layout"] == "diary"
    items = client.get("/api/v1/vitals/measurements", params={"person_id": pid, "type": "bp"}).json()["items"]
    assert {m["context"]["slot"] for m in items} == {"morning", "evening"}


def test_generic_csv_mapping(admin_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    csv_text = (
        "Zeitpunkt;Gewicht (kg);Temperatur °C;SpO2 (%);Bemerkung\n"
        "02.11.2026 07:10;72,4;36,8;97;\n"
        "03.11.26 7:15 Uhr;72,1;;98;morgens\n"
        "46000,3125;71,9;37,1;;Excel-Seriennummer\n"
        "kaputt;70;;;\n"
    )
    body = _post(client, "preview", pid, csv_text.encode("cp1252"), "werte.csv").json()
    assert body["layout"] == "generic" and body["fileFormat"] == "csv"
    fields = [c["field"] for c in body["options"]["columns"]]
    assert fields == ["datetime", "weight", "temperature", "spo2", "note"]
    by_type: dict[str, list[dict]] = {}
    for row in body["rows"]:
        by_type.setdefault(row["type"], []).append(row)
    assert [r["values"]["value"] for r in by_type["weight"][:3]] == [72.4, 72.1, 71.9]
    assert by_type["weight"][1]["at"] == "2026-11-03T06:15:00Z"
    assert by_type["weight"][2]["at"].startswith("2025-12-09T06:30")  # Excel serial 46000.3125 (local 07:30)
    assert by_type["temperature"][0]["values"]["value"] == 36.8
    assert by_type["weight"][3]["errors"] == ["invalid_date"]
    assert body["counts"]["new"] == 7 and body["counts"]["error"] == 1

    # remap: ignore the SpO2 column, the note column now feeds the device field
    options = body["options"]
    options["columns"][3]["field"] = None
    options["columns"][4]["field"] = "device"
    remapped = _post(client, "preview", pid, csv_text.encode("cp1252"), "werte.csv", options).json()
    assert remapped["counts"]["new"] == 5 and not any(r["type"] == "spo2" for r in remapped["rows"])
    assert any(r["device"] == "morgens" for r in remapped["rows"])


def test_import_errors_and_access(admin_client: TestClient, member_client: TestClient, person: dict) -> None:
    client, pid = admin_client, person["id"]
    empty = _post(client, "preview", pid, b"", "leer.csv")
    assert empty.status_code == 400 and empty.json()["detail"]["code"] == "empty_file"
    broken = _post(client, "preview", pid, b"PK\x03\x04garbage", "kaputt.xlsx")
    assert broken.status_code == 400 and broken.json()["detail"]["code"] == "unreadable_file"
    bad_options = client.post(
        "/api/v1/vitals/import/preview",
        data={"person_id": pid, "options": "{not json"},
        files={"file": ("a.csv", b"Datum;Gewicht\n01.01.2026;70\n", "text/csv")},
    )
    assert bad_options.json()["detail"]["code"] == "invalid_options"
    denied = _post(member_client, "preview", pid, format_a(), "geraet.xlsx")
    assert denied.status_code == 403


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("03.12.2026", date(2026, 12, 3)),
        ("3.12.26", date(2026, 12, 3)),
        ("2026-12-03", date(2026, 12, 3)),
        ("Do, 03.12.2026", date(2026, 12, 3)),
        ("3. Dez. 2026", date(2026, 12, 3)),
        (46359, date(2026, 12, 3)),
        ("46359", date(2026, 12, 3)),
        (datetime(2026, 12, 3, 0, 0), date(2026, 12, 3)),
    ],
)
def test_parse_date(raw: object, expected: date) -> None:
    assert tabular.parse_date(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("08:15", time(8, 15)),
        ("8.15 Uhr", time(8, 15)),
        ("8 Uhr", time(8, 0)),
        (0.34375, time(8, 15)),
        ("7:05 pm", time(19, 5)),
    ],
)
def test_parse_time(raw: object, expected: time) -> None:
    assert tabular.parse_time(raw) == expected


def test_parse_number() -> None:
    assert tabular.parse_number("72,4") == 72.4
    assert tabular.parse_number("120 mmHg") == 120
    assert tabular.parse_number("1.234,5") == 1234.5
    assert tabular.parse_number("") is None
    with pytest.raises(tabular.CellError):
        tabular.parse_number("120/80")
