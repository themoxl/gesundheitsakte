"""Import samples for the vitals module: blood pressure XLSX (two layouts), Health Auto Export JSON and a
mini Apple Health ``export.xml``. Each comes with a golden list of the observations it contains."""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from .common import DEMO_LABEL, FAMILY, rng

FORMAT_A_HEADER = ["Datum", "Uhrzeit", "Systolisch (mmHg)", "Diastolisch (mmHg)", "Puls (1/min)", "Notiz"]
FORMAT_B_HEADER = ["Datum", "Morgens Sys", "Morgens Dia", "Morgens Puls", "Abends Sys", "Abends Dia", "Abends Puls"]
FIXED_ZIP_TIME = (2026, 12, 1, 0, 0, 0)
FIXED_DOC_TIME = "2026-12-01T00:00:00Z"

LOINC = {
    "systolic": "8480-6",
    "diastolic": "8462-4",
    "pulse": "8867-4",
    "weight": "29463-7",
    "temperature": "8310-5",
    "spo2": "2708-6",
}
CET = timezone(timedelta(hours=1))
CEST = timezone(timedelta(hours=2))


def _normalize_xlsx(data: bytes) -> bytes:
    """Rewrite the zip with fixed timestamps and fixed document properties (deterministic bytes)."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename == "docProps/core.xml":
                text = content.decode("utf-8")
                text = re.sub(
                    r"(<dcterms:created[^>]*>)[^<]*(</dcterms:created>)", rf"\g<1>{FIXED_DOC_TIME}\g<2>", text
                )
                text = re.sub(
                    r"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)", rf"\g<1>{FIXED_DOC_TIME}\g<2>", text
                )
                content = text.encode("utf-8")
            entry = zipfile.ZipInfo(info.filename, date_time=FIXED_ZIP_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            target.writestr(entry, content)
    return out.getvalue()


def _workbook(title: str) -> Any:
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.properties.title = f"{title} ({DEMO_LABEL})"
    workbook.properties.subject = DEMO_LABEL
    workbook.properties.creator = "Gesundheitsakte Demo-Generator"
    workbook.properties.created = datetime(2026, 12, 1)
    workbook.properties.modified = datetime(2026, 12, 1)
    return workbook


def _info_sheet(workbook: Any, lines: list[str]) -> None:
    sheet = workbook.create_sheet("Hinweis")
    for i, line in enumerate([DEMO_LABEL, *lines], start=1):
        sheet.cell(row=i, column=1, value=line)
    sheet.column_dimensions["A"].width = 90


def _save(workbook: Any) -> bytes:
    buffer = io.BytesIO()
    workbook.active = 0
    workbook.save(buffer)
    return _normalize_xlsx(buffer.getvalue())


def _bp(random: Any, base_sys: int, base_dia: int, base_pulse: int) -> tuple[int, int, int]:
    return (
        base_sys + random.randint(-8, 10),
        base_dia + random.randint(-6, 6),
        base_pulse + random.randint(-7, 9),
    )


def bp_format_a() -> tuple[bytes, dict[str, Any]]:
    """One row per measurement (Jonas, November 2026, mornings and evenings)."""
    random = rng("bp-format-a")
    workbook = _workbook("Blutdruck-Tagebuch")
    sheet = workbook.active
    sheet.title = "Messungen"
    sheet.append(FORMAT_A_HEADER)
    notes = {3: "nach Kaffee", 9: "Stress im Büro", 14: "nach Sport", 22: "schlecht geschlafen", 27: "Kopfschmerzen"}
    measurements: list[dict[str, Any]] = []
    for day in range(1, 31):
        when = date(2026, 11, day)
        for slot, (hour, base) in enumerate(((7, (136, 87, 66)), (21, (131, 84, 71)))):
            minute = random.randint(0, 45)
            sys_, dia, pulse = _bp(random, *base)
            note = notes.get(day, "") if slot == 0 else ""
            sheet.append([when, time(hour, minute), sys_, dia, pulse, note or None])
            measurements.append(
                {
                    "at": datetime(2026, 11, day, hour, minute).isoformat(timespec="minutes"),
                    "systolic": sys_,
                    "diastolic": dia,
                    "pulse": pulse,
                    "note": note,
                }
            )
    for row in sheet.iter_rows(min_row=2):
        row[0].number_format = "DD.MM.YYYY"
        row[1].number_format = "HH:MM"
    for column, width in zip("ABCDEF", (12, 9, 18, 19, 13, 24), strict=True):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    _info_sheet(workbook, ["Format A: eine Zeile pro Messung.", "Person: Jonas Beispiel (fiktiv). Zeiten: Ortszeit."])
    golden = {
        "title": "Blutdruck-Tabelle Format A (eine Zeile pro Messung)",
        "person": "jonas",
        "documentKind": "import",
        "documentDate": None,
        "provider": None,
        "strategy": "import",
        "import": {
            "format": "bp_xlsx_a",
            "sheet": "Messungen",
            "header": FORMAT_A_HEADER,
            "timezone": "Europe/Berlin (local time, no offset in the file)",
            "rows": len(measurements),
            "measurements": measurements,
        },
    }
    return _save(workbook), golden


def bp_format_b() -> tuple[bytes, dict[str, Any]]:
    """One row per day with morning and evening values (Mara, November 2026; some evenings missing)."""
    random = rng("bp-format-b")
    workbook = _workbook("Blutdruck Morgens/Abends")
    sheet = workbook.active
    sheet.title = "Blutdruck"
    sheet.append(FORMAT_B_HEADER)
    measurements: list[dict[str, Any]] = []
    missing_evenings = {6, 13, 20, 25}
    for day in range(1, 31):
        when = date(2026, 11, day)
        morning = _bp(random, 118, 76, 64)
        evening = _bp(random, 114, 73, 68)
        row: list[Any] = [when, *morning]
        measurements.append(
            {
                "date": when.isoformat(),
                "slot": "morning",
                "systolic": morning[0],
                "diastolic": morning[1],
                "pulse": morning[2],
            }
        )
        if day in missing_evenings:
            row.extend([None, None, None])
        else:
            row.extend(evening)
            measurements.append(
                {
                    "date": when.isoformat(),
                    "slot": "evening",
                    "systolic": evening[0],
                    "diastolic": evening[1],
                    "pulse": evening[2],
                }
            )
        sheet.append(row)
    for cells in sheet.iter_rows(min_row=2):
        cells[0].number_format = "DD.MM.YYYY"
    for column, width in zip("ABCDEFG", (12, 13, 13, 14, 12, 12, 13), strict=True):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    _info_sheet(workbook, ["Format B: eine Zeile pro Tag (morgens/abends).", "Person: Mara Beispiel (fiktiv)."])
    golden = {
        "title": "Blutdruck-Tabelle Format B (eine Zeile pro Tag)",
        "person": "mara",
        "documentKind": "import",
        "documentDate": None,
        "provider": None,
        "strategy": "import",
        "import": {
            "format": "bp_xlsx_b",
            "sheet": "Blutdruck",
            "header": FORMAT_B_HEADER,
            "timezone": "Europe/Berlin (dates only)",
            "rows": 30,
            "measurements": measurements,
        },
    }
    return _save(workbook), golden


def _hae_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S %z")


def health_auto_export() -> tuple[bytes, dict[str, Any]]:
    """Health Auto Export (iOS) REST/JSON sample, November 2026 (CET, +0100)."""
    random = rng("health-auto-export")
    source = "Demo-Uhr (fiktiv)"
    bp_data, hr_data, weight_data, temp_data, spo2_data, step_data = [], [], [], [], [], []
    observations: list[dict[str, Any]] = []
    for day in range(1, 15):
        at = datetime(2026, 11, day, 7, 30, tzinfo=CET)
        sys_, dia, _ = _bp(random, 118, 76, 64)
        bp_data.append({"date": _hae_time(at), "systolic": sys_, "diastolic": dia, "source": source})
        observations.append(
            {
                "loinc": LOINC["systolic"],
                "metric": "blood_pressure",
                "at": at.isoformat(),
                "value": sys_,
                "unit": "mm[Hg]",
            }
        )
        observations.append(
            {
                "loinc": LOINC["diastolic"],
                "metric": "blood_pressure",
                "at": at.isoformat(),
                "value": dia,
                "unit": "mm[Hg]",
            }
        )
        day_at = datetime(2026, 11, day, 0, 0, tzinfo=CET)
        avg = 66 + random.randint(-4, 6)
        low, high = avg - random.randint(10, 16), avg + random.randint(30, 55)
        hr_data.append({"date": _hae_time(day_at), "Min": low, "Avg": avg, "Max": high, "source": source})
        observations.append(
            {
                "loinc": LOINC["pulse"],
                "metric": "heart_rate",
                "at": day_at.isoformat(),
                "value": avg,
                "min": low,
                "max": high,
                "unit": "/min",
            }
        )
        step_data.append({"date": _hae_time(day_at), "qty": 6000 + random.randint(0, 5000), "source": source})
    for day in (1, 3, 5, 8, 10, 12, 14, 15):
        at = datetime(2026, 11, day, 6, 50, tzinfo=CET)
        kg = round(64.0 + random.uniform(-0.6, 0.6), 1)
        weight_data.append({"date": _hae_time(at), "qty": kg, "source": "Demo-Waage (fiktiv)"})
        observations.append(
            {"loinc": LOINC["weight"], "metric": "weight_body_mass", "at": at.isoformat(), "value": kg, "unit": "kg"}
        )
    for day, value in ((9, 37.9), (9, 38.4), (10, 37.4)):
        at = datetime(2026, 11, day, 18 if value > 38 else 8, 0, tzinfo=CET)
        temp_data.append({"date": _hae_time(at), "qty": value, "source": "Demo-Thermometer (fiktiv)"})
        observations.append(
            {
                "loinc": LOINC["temperature"],
                "metric": "body_temperature",
                "at": at.isoformat(),
                "value": value,
                "unit": "Cel",
            }
        )
    for day in (2, 6, 9, 11, 13):
        at = datetime(2026, 11, day, 23, 10, tzinfo=CET)
        value = 95 + random.randint(0, 4)
        spo2_data.append({"date": _hae_time(at), "qty": value, "source": source})
        observations.append(
            {
                "loinc": LOINC["spo2"],
                "metric": "blood_oxygen_saturation",
                "at": at.isoformat(),
                "value": value,
                "unit": "%",
            }
        )
    document = {
        "data": {
            "metrics": [
                {"name": "blood_pressure", "units": "mmHg", "data": bp_data},
                {"name": "heart_rate", "units": "count/min", "data": hr_data},
                {"name": "weight_body_mass", "units": "kg", "data": weight_data},
                {"name": "body_temperature", "units": "degC", "data": temp_data},
                {"name": "blood_oxygen_saturation", "units": "%", "data": spo2_data},
                {"name": "step_count", "units": "count", "data": step_data},
            ]
        },
        "_demo": f"{DEMO_LABEL} – Mara Beispiel, Musterdaten im Format von Health Auto Export (iOS)",
    }
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    golden = {
        "title": "Health Auto Export (iOS) JSON",
        "person": "mara",
        "documentKind": "import",
        "documentDate": None,
        "provider": None,
        "strategy": "import",
        "import": {
            "format": "health_auto_export",
            "ignoredMetrics": ["step_count"],
            "observations": observations,
        },
    }
    return text.encode("utf-8"), golden


def _apple_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S %z")


def apple_health_export() -> tuple[bytes, dict[str, Any]]:
    """A tiny Apple Health ``export.xml`` (October 2026, CEST +0200 until the 25th)."""
    random = rng("apple-health")
    person = FAMILY["mara"]
    source = 'sourceName="Demo-Uhr (fiktiv)" sourceVersion="1.0"'
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!DOCTYPE HealthData [",
        "<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation)*)>",
        "<!ATTLIST HealthData locale CDATA #REQUIRED>",
        "<!ELEMENT ExportDate EMPTY>",
        "<!ELEMENT Me EMPTY>",
        "<!ELEMENT Record EMPTY>",
        "<!ELEMENT Correlation (Record*)>",
        "]>",
        f"<!-- {DEMO_LABEL}: Mara Beispiel, Musterdaten im Format des Apple-Health-Exports -->",
        '<HealthData locale="de_DE">',
        f' <ExportDate value="{_apple_time(datetime(2026, 11, 1, 9, 0, tzinfo=CET))}"/>',
        f' <Me HKCharacteristicTypeIdentifierDateOfBirth="{person.birth_date.isoformat()}" '
        'HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexFemale" '
        'HKCharacteristicTypeIdentifierBloodType="HKBloodTypeNotSet" '
        'HKCharacteristicTypeIdentifierFitzpatrickSkinType="HKFitzpatrickSkinTypeNotSet"/>',
    ]
    observations: list[dict[str, Any]] = []

    def record(kind: str, unit: str, at: datetime, value: str, indent: str = " ") -> str:
        stamp = _apple_time(at)
        return (
            f'{indent}<Record type="{kind}" {source} unit="{unit}" creationDate="{stamp}" '
            f'startDate="{stamp}" endDate="{stamp}" value="{value}"/>'
        )

    for day in (3, 7, 12, 18, 23):
        at = datetime(2026, 10, day, 7, 45, tzinfo=CEST)
        sys_, dia, _ = _bp(random, 117, 75, 64)
        stamp = _apple_time(at)
        lines.append(
            f' <Correlation type="HKCorrelationTypeIdentifierBloodPressure" {source} '
            f'creationDate="{stamp}" startDate="{stamp}" endDate="{stamp}">'
        )
        lines.append(record("HKQuantityTypeIdentifierBloodPressureSystolic", "mmHg", at, str(sys_), "  "))
        lines.append(record("HKQuantityTypeIdentifierBloodPressureDiastolic", "mmHg", at, str(dia), "  "))
        lines.append(" </Correlation>")
        observations.append({"loinc": LOINC["systolic"], "at": at.isoformat(), "value": sys_, "unit": "mm[Hg]"})
        observations.append({"loinc": LOINC["diastolic"], "at": at.isoformat(), "value": dia, "unit": "mm[Hg]"})
    for day in (3, 7, 12, 18, 23):
        at = datetime(2026, 10, day, 12, 15, tzinfo=CEST)
        bpm = 64 + random.randint(-5, 12)
        lines.append(record("HKQuantityTypeIdentifierHeartRate", "count/min", at, str(bpm)))
        observations.append({"loinc": LOINC["pulse"], "at": at.isoformat(), "value": bpm, "unit": "/min"})
    for day in (4, 14, 24):
        at = datetime(2026, 10, day, 6, 55, tzinfo=CEST)
        kg = round(64.2 + random.uniform(-0.5, 0.5), 1)
        lines.append(record("HKQuantityTypeIdentifierBodyMass", "kg", at, f"{kg:.1f}"))
        observations.append({"loinc": LOINC["weight"], "at": at.isoformat(), "value": kg, "unit": "kg"})
    for day, value in ((16, 37.2), (17, 38.1)):
        at = datetime(2026, 10, day, 19, 0, tzinfo=CEST)
        lines.append(record("HKQuantityTypeIdentifierBodyTemperature", "degC", at, f"{value:.1f}"))
        observations.append({"loinc": LOINC["temperature"], "at": at.isoformat(), "value": value, "unit": "Cel"})
    for day in (5, 11, 21):
        at = datetime(2026, 10, day, 23, 30, tzinfo=CEST)
        fraction = (95 + random.randint(0, 4)) / 100
        lines.append(record("HKQuantityTypeIdentifierOxygenSaturation", "%", at, f"{fraction:.2f}"))
        observations.append({"loinc": LOINC["spo2"], "at": at.isoformat(), "value": round(fraction * 100), "unit": "%"})
    lines.append(
        record("HKQuantityTypeIdentifierStepCount", "count", datetime(2026, 10, 12, 18, 0, tzinfo=CEST), "8421")
    )
    lines.append("</HealthData>")
    text = "\n".join(lines) + "\n"
    golden = {
        "title": "Apple Health export.xml (Auszug)",
        "person": "mara",
        "documentKind": "import",
        "documentDate": None,
        "provider": None,
        "strategy": "import",
        "import": {
            "format": "apple_health_xml",
            "notes": "OxygenSaturation is stored as a fraction (0.97) in the export; golden value in percent.",
            "ignoredTypes": ["HKQuantityTypeIdentifierStepCount"],
            "observations": observations,
        },
    }
    return text.encode("utf-8"), golden
