"""Demo generator (demo/generate): determinism, barcode payload validity, document content vs. golden."""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.config import REPO_ROOT

GENERATE_DIR = REPO_ROOT / "demo" / "generate"
DEMO_DIR = REPO_ROOT / "demo"


def _demogen() -> Any:
    if str(GENERATE_DIR) not in sys.path:
        sys.path.insert(0, str(GENERATE_DIR))
    return importlib.import_module("demogen")


@pytest.fixture(scope="module")
def demogen() -> Any:
    return _demogen()


@pytest.fixture(scope="module")
def outputs(demogen: Any) -> dict[str, bytes]:
    return demogen.generate()


@pytest.fixture(scope="module")
def barcodes(demogen: Any) -> Any:
    return importlib.import_module("demogen.barcodes")


def golden(name: str) -> dict[str, Any]:
    return json.loads((DEMO_DIR / "golden" / f"{name}.json").read_text(encoding="utf-8"))


# --- determinism -----------------------------------------------------------------------------------
def test_generator_is_deterministic(demogen: Any, outputs: dict[str, bytes]) -> None:
    again = demogen.generate()
    assert sorted(again) == sorted(outputs)
    different = [name for name in outputs if outputs[name] != again[name]]
    assert different == []


def test_committed_golden_and_text_files_are_current(outputs: dict[str, bytes]) -> None:
    """Golden files, JSON/XML samples and the manifest (without binary hashes) match a fresh generation."""
    spec = importlib.util.spec_from_file_location("demo_build", GENERATE_DIR / "build.py")
    assert spec is not None and spec.loader is not None
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    for relpath, data in outputs.items():
        if relpath.startswith("golden/") or relpath.endswith((".json", ".xml")):
            committed = (DEMO_DIR / relpath).read_bytes()
            assert build._comparable(relpath, committed) == build._comparable(relpath, data), relpath
    assert all(len(data) < 1024 * 1024 for data in outputs.values())


def test_every_file_is_marked_as_demo(outputs: dict[str, bytes]) -> None:
    import pdfplumber
    from openpyxl import load_workbook

    for relpath, data in outputs.items():
        if relpath.endswith(".pdf") and "scan" not in relpath:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                assert "DEMO – fiktive Daten" in pdf.pages[0].extract_text(), relpath
        elif relpath.endswith((".json", ".xml")):
            assert "DEMO" in data.decode("utf-8"), relpath
        elif relpath.endswith(".xlsx"):
            workbook = load_workbook(io.BytesIO(data))
            assert "DEMO" in (workbook.properties.title or "") and workbook.sheetnames[1] == "Hinweis"


# --- PZN / PPN / IFA ------------------------------------------------------------------------------
def test_pzn_and_ppn_check_digits(barcodes: Any) -> None:
    assert barcodes.make_pzn("1234567") == "12345678"  # IFA example
    assert barcodes.make_ppn("12345678") == "111234567842"  # IFA example PPN
    assert barcodes.is_valid_ppn("111234567842") and not barcodes.is_valid_ppn("111234567843")
    for pzn in ("99990019", "99990025", "99990031"):
        assert barcodes.is_valid_pzn(pzn)
        assert not barcodes.is_valid_pzn(pzn[:7] + str((int(pzn[7]) + 1) % 10))
    with pytest.raises(ValueError):
        barcodes.make_pzn("0000003")  # 3 * 7 = 21 -> remainder 10 -> never issued
    assert barcodes.pzn_check_digit("0000003") is None


def test_ifa_payload_structure(barcodes: Any) -> None:
    data = golden("packung-rx-datamatrix.png")
    code = data["barcodes"][0]
    payload = code["payload"]
    assert payload.startswith("[)>\x1e06\x1d") and payload.endswith("\x1e\x04")
    assert re.fullmatch(r"\[\)>\x1e06\x1d9N11\d{10}\x1d1T[^\x1d]+\x1dD\d{6}\x1dS[^\x1d\x1e]+\x1e\x04", payload)
    fields = barcodes.parse_ifa_payload(payload)
    ppn = fields["9N"]
    assert barcodes.is_valid_ppn(ppn) and ppn[2:10] == code["pzn"] and barcodes.is_valid_pzn(code["pzn"])
    assert fields["1T"] == code["batch"] and fields["S"] == code["serial"]
    assert date(2000 + int(fields["D"][:2]), int(fields["D"][2:4]), int(fields["D"][4:])) == date.fromisoformat(
        code["expiry"]
    )
    assert payload == barcodes.ifa_payload(
        code["pzn"], code["batch"], date.fromisoformat(code["expiry"]), code["serial"]
    )


def test_rx_image_contains_exactly_the_expected_datamatrix(barcodes: Any) -> None:
    """Sample the module grid of the committed PNG and compare it with a fresh encoding of the payload."""
    from PIL import Image

    code = golden("packung-rx-datamatrix.png")["barcodes"][0]
    geometry = code["geometry"]
    image = Image.open(DEMO_DIR / "documents" / "packung-rx-datamatrix.png").convert("L")
    pixels: Any = image.load()
    expected = barcodes.datamatrix_matrix(code["payload"])
    module, quiet = geometry["module"], geometry["quiet"]
    for r, row in enumerate(expected):
        for c, bit in enumerate(row):
            x = geometry["x"] + (quiet + c) * module + module // 2
            y = geometry["y"] + (quiet + r) * module + module // 2
            assert (pixels[x, y] < 128) == bool(bit), (r, c)
    # quiet zone stays white
    assert pixels[geometry["x"] + 2, geometry["y"] + 2] > 200


def test_otc_image_code39_decodes_to_valid_pzn(barcodes: Any) -> None:
    from PIL import Image

    code = golden("packung-otc-code39.png")["barcodes"][0]
    geometry = code["geometry"]
    image = Image.open(DEMO_DIR / "documents" / "packung-otc-code39.png").convert("L")
    y = geometry["y"] + geometry["height"] // 2
    row = [image.getpixel((x, y)) for x in range(geometry["x"], geometry["x"] + geometry["width"])]
    text = barcodes.decode_code39_row(row)
    assert text == code["payload"] == f"-{code['pzn']}"
    assert barcodes.is_valid_pzn(text[1:])


def test_code39_table_is_consistent(barcodes: Any) -> None:
    table = barcodes.CODE39
    assert len(table) == 44 and len(set(table.values())) == 44
    assert all(len(p) == 9 and p.count("w") == 3 for p in table.values())
    assert table["*"] == "nwnnwnwnn" and table["0"] == "nnnwwnwnn" and table["-"] == "nwnnnnwnw"
    image = barcodes.render_code39("-12345678")
    row = [image.getpixel((x, image.height // 2)) for x in range(image.width)]
    assert barcodes.decode_code39_row(row) == "-12345678"


# --- BMP ------------------------------------------------------------------------------------------
def test_bmp_xml_is_valid_kbv_28_latin1(barcodes: Any) -> None:
    from defusedxml import ElementTree

    data = golden("medikationsplan.pdf")
    code = data["barcodes"][0]
    xml = code["payload"]
    raw = xml.encode("iso-8859-1")
    assert len(raw) <= 1400 and code["bytes"] == len(raw) and not xml.startswith("<?xml")
    assert "ü" in xml  # exercises the Latin-1 path
    # no XML declaration: the raw bytes must be decoded as Latin-1 before parsing (expat would assume UTF-8)
    root = ElementTree.fromstring(raw.decode("iso-8859-1"))
    assert root.tag == "MP" and root.get("v") == "028" and re.fullmatch(r"[0-9A-F]{32}", root.get("U") or "")
    assert root.get("l") == "de-DE"
    patient = root.find("P")
    assert patient is not None and patient.get("b") == "19810902" and patient.get("f") == "Beispiel"
    sections = root.findall("S")
    assert [s.get("c") for s in sections] == ["412", "411"]
    meds = [m for s in sections for m in s.findall("M")]
    pzns = [m.get("p") for m in meds if m.get("p")]
    assert pzns and all(barcodes.is_valid_pzn(p) for p in pzns)
    without_pzn = [m for m in meds if not m.get("p")]
    assert without_pzn and all(m.get("a") and m.find("W") is not None for m in without_pzn)
    assert all(m.get("du") == "1" for m in meds)
    items = data["targets"][0]["items"]
    assert [i["pzn"] for i in items if i["pzn"]] == pzns
    # the DataMatrix encodation round-trips Latin-1 (incl. Upper Shift)
    encoded, _ = barcodes.encode_ascii_latin1(xml)
    assert barcodes.decode_ascii_latin1(encoded)[0] == xml
    rows, cols = code["symbolSize"]
    matrix = barcodes.datamatrix_matrix(xml)
    assert (len(matrix), len(matrix[0])) == (rows, cols)


# --- documents vs golden ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["labor-klassisch.pdf", "labor-kumulativ.pdf", "arztbrief-hausarzt.pdf"])
def test_text_layer_contains_golden_values(name: str) -> None:
    import pdfplumber

    with pdfplumber.open(DEMO_DIR / "documents" / name) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    data = golden(name)
    for target in data["targets"]:
        for item in target["items"]:
            for key in ("name", "value", "unit", "reference", "icd10"):
                if item.get(key):
                    assert item[key] in text, (name, key, item[key])


def test_scan_has_no_text_layer() -> None:
    import pdfplumber

    path = DEMO_DIR / "documents" / "labor-scan.pdf"
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) == 1
        assert not (pdf.pages[0].extract_text() or "").strip()
        assert len(pdf.pages[0].images) == 1
    assert golden("labor-scan.pdf")["strategy"] == "ocr"


def test_cumulative_golden_has_one_item_per_date() -> None:
    items = golden("labor-kumulativ.pdf")["targets"][0]["items"]
    dates = {i["date"] for i in items}
    assert dates == {"2025-03-10", "2025-09-15", "2026-03-02", "2026-09-21"}
    assert len({(i["name"], i["date"]) for i in items}) == len(items) == 14 * 4 - 2  # two "–" cells


# --- import samples --------------------------------------------------------------------------------
def test_blood_pressure_xlsx_layouts() -> None:
    from openpyxl import load_workbook

    a = load_workbook(DEMO_DIR / "imports" / "blutdruck-format-a.xlsx")
    sheet = a.worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    assert list(rows[0]) == ["Datum", "Uhrzeit", "Systolisch (mmHg)", "Diastolisch (mmHg)", "Puls (1/min)", "Notiz"]
    expected = golden("blutdruck-format-a.xlsx")["import"]["measurements"]
    assert len(rows) - 1 == len(expected) == 60
    first: Any = rows[1]
    assert first[0].date() == date(2026, 11, 1) and f"{first[1]:%H:%M}" == expected[0]["at"][11:16]
    assert (first[2], first[3], first[4]) == (expected[0]["systolic"], expected[0]["diastolic"], expected[0]["pulse"])

    b = load_workbook(DEMO_DIR / "imports" / "blutdruck-format-b.xlsx")
    rows = list(b.worksheets[0].iter_rows(values_only=True))
    header = ["Datum", "Morgens Sys", "Morgens Dia", "Morgens Puls", "Abends Sys", "Abends Dia", "Abends Puls"]
    assert list(rows[0]) == header
    assert len(rows) - 1 == 30
    empty_evenings = [r for r in rows[1:] if r[4] is None]
    measurements = golden("blutdruck-format-b.xlsx")["import"]["measurements"]
    assert len(empty_evenings) == 4 and len(measurements) == 60 - 4


def test_health_auto_export_sample() -> None:
    data = json.loads((DEMO_DIR / "imports" / "health-auto-export.json").read_text(encoding="utf-8"))
    metrics = {m["name"]: m for m in data["data"]["metrics"]}
    assert {"blood_pressure", "heart_rate", "weight_body_mass", "step_count"} <= set(metrics)
    stamp = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4}$")
    assert metrics["blood_pressure"]["units"] == "mmHg"
    for point in metrics["blood_pressure"]["data"]:
        assert stamp.match(point["date"]) and {"systolic", "diastolic"} <= set(point)
    for point in metrics["heart_rate"]["data"]:
        assert {"Avg", "Min", "Max"} <= set(point) and point["Min"] <= point["Avg"] <= point["Max"]
    assert all("qty" in p for p in metrics["weight_body_mass"]["data"])
    expected = golden("health-auto-export.json")["import"]["observations"]
    bp = sum(1 for o in expected if o["metric"] == "blood_pressure")
    assert bp == 2 * len(metrics["blood_pressure"]["data"])


def test_apple_health_export_sample() -> None:
    from defusedxml import ElementTree

    root: Any = ElementTree.parse(DEMO_DIR / "imports" / "apple-health-export.xml").getroot()
    assert root.tag == "HealthData" and root.find("Me") is not None
    correlations = root.findall("Correlation")
    assert correlations and all(len(c.findall("Record")) == 2 for c in correlations)
    records = root.findall("Record") + [r for c in correlations for r in c.findall("Record")]
    observations = golden("apple-health-export.xml")["import"]["observations"]
    assert len(records) == len(observations) + 1  # + one ignored StepCount record
    spo2 = [r for r in records if r.get("type") == "HKQuantityTypeIdentifierOxygenSaturation"]
    assert spo2 and all(0 < float(r.get("value") or 0) < 1 for r in spo2)


def test_golden_files_reference_existing_documents(demogen: Any) -> None:
    for path in sorted((DEMO_DIR / "golden").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["version"] == 1 and (DEMO_DIR / data["file"]).is_file()
        assert path.name == f"{Path(data['file']).name}.json"
        assert data["person"] in {"mara", "jonas", "lina", "paul"}
        for target in data.get("targets", []):
            assert target["module"] and target["id"]
            for item in target["items"]:
                assert all(key in item for key in target["itemKey"])
