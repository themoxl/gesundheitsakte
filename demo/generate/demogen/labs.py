"""Three lab report layouts: (a) classic table, (b) cumulative report, (c) scan (image only, no text layer)."""

from __future__ import annotations

import io
from datetime import date
from typing import Any

from .common import DEMO_LABEL, FAMILY, PROVIDERS, de_date, demo_marks, new_canvas, provider_letterhead, rng

Row = tuple[str, str, str, str, str]  # name, value, unit, reference, flag (as printed)

# --- (a) classic -----------------------------------------------------------------------------------
CLASSIC_PERSON = "mara"
CLASSIC_COLLECTED = date(2026, 3, 12)
CLASSIC_REPORTED = date(2026, 3, 13)
CLASSIC_SECTIONS: list[tuple[str, list[Row]]] = [
    (
        "Hämatologie",
        [
            ("Leukozyten", "6,4", "Tsd/µl", "3,9 – 10,2", ""),
            ("Erythrozyten", "4,52", "Mio/µl", "3,9 – 5,2", ""),
            ("Hämoglobin", "13,1", "g/dl", "12,0 – 15,4", ""),
            ("Hämatokrit", "39,8", "%", "35,5 – 45,5", ""),
            ("MCV", "88", "fl", "80 – 99", ""),
            ("MCH", "29,0", "pg", "27,0 – 33,5", ""),
            ("MCHC", "32,9", "g/dl", "31,5 – 36,0", ""),
            ("Thrombozyten", "268", "Tsd/µl", "150 – 370", ""),
        ],
    ),
    (
        "Klinische Chemie",
        [
            ("Glucose nüchtern", "92", "mg/dl", "70 – 99", ""),
            ("HbA1c", "5,4", "%", "< 5,7", ""),
            ("Cholesterin gesamt", "214", "mg/dl", "< 200", "H"),
            ("HDL-Cholesterin", "62", "mg/dl", "> 45", ""),
            ("LDL-Cholesterin", "128", "mg/dl", "< 116", "H"),
            ("Triglyceride", "104", "mg/dl", "< 150", ""),
            ("Kreatinin", "0,78", "mg/dl", "0,50 – 0,90", ""),
            ("eGFR (CKD-EPI)", "> 90", "ml/min/1,73m²", "> 60", ""),
            ("GOT (AST)", "21", "U/l", "< 35", ""),
            ("GPT (ALT)", "18", "U/l", "< 35", ""),
            ("Gamma-GT", "15", "U/l", "< 40", ""),
        ],
    ),
    (
        "Endokrinologie / Vitamine",
        [
            ("TSH basal", "1,82", "mU/l", "0,27 – 4,20", ""),
            ("Ferritin", "28", "ng/ml", "13 – 150", ""),
            ("25-OH-Vitamin D", "18,4", "ng/ml", "30 – 100", "L"),
        ],
    ),
    ("Entzündung", [("CRP", "< 0,6", "mg/l", "< 5,0", "")]),
]

# --- (b) cumulative --------------------------------------------------------------------------------
CUMULATIVE_PERSON = "jonas"
CUMULATIVE_DATES = [date(2025, 3, 10), date(2025, 9, 15), date(2026, 3, 2), date(2026, 9, 21)]
CUMULATIVE_REPORTED = date(2026, 9, 22)
# name, unit, reference, [value per date] - "–" = not determined; trailing " H"/" L" = printed flag
CUMULATIVE_ROWS: list[tuple[str, str, str, list[str]]] = [
    ("Glucose nüchtern", "mg/dl", "70 – 99", ["98", "104 H", "101 H", "97"]),
    ("HbA1c", "%", "< 5,7", ["5,6", "5,8 H", "5,9 H", "5,7 H"]),
    ("Cholesterin gesamt", "mg/dl", "< 200", ["236 H", "228 H", "205 H", "198"]),
    ("HDL-Cholesterin", "mg/dl", "> 40", ["44", "46", "47", "49"]),
    ("LDL-Cholesterin", "mg/dl", "< 116", ["162 H", "151 H", "128 H", "119 H"]),
    ("Triglyceride", "mg/dl", "< 150", ["188 H", "166 H", "142", "131"]),
    ("Kreatinin", "mg/dl", "0,70 – 1,20", ["1,02", "0,98", "1,05", "1,01"]),
    ("eGFR (CKD-EPI)", "ml/min/1,73m²", "> 60", ["88", "92", "86", "89"]),
    ("Harnsäure", "mg/dl", "3,4 – 7,0", ["7,4 H", "7,1 H", "6,6", "6,4"]),
    ("GPT (ALT)", "U/l", "< 50", ["41", "38", "33", "29"]),
    ("Gamma-GT", "U/l", "< 60", ["58", "49", "42", "37"]),
    ("Kalium", "mmol/l", "3,5 – 5,1", ["4,3", "4,6", "4,4", "4,5"]),
    ("Natrium", "mmol/l", "136 – 145", ["140", "139", "141", "140"]),
    ("TSH basal", "mU/l", "0,27 – 4,20", ["2,10", "–", "1,95", "–"]),
]

# --- (c) scan --------------------------------------------------------------------------------------
SCAN_PERSON = "lina"
SCAN_COLLECTED = date(2026, 10, 6)
SCAN_REPORTED = date(2026, 10, 7)
SCAN_ROWS: list[Row] = [
    ("Leukozyten", "7,8", "Tsd/µl", "4,5 – 13,5", ""),
    ("Erythrozyten", "4,6", "Mio/µl", "4,0 – 5,2", ""),
    ("Hämoglobin", "12,6", "g/dl", "11,5 – 15,5", ""),
    ("Hämatokrit", "37,2", "%", "35 – 45", ""),
    ("MCV", "81", "fl", "77 – 95", ""),
    ("Thrombozyten", "312", "Tsd/µl", "150 – 450", ""),
    ("CRP", "3,1", "mg/l", "< 5,0", ""),
    ("Ferritin", "19", "ng/ml", "7 – 140", ""),
    ("Eisen", "58", "µg/dl", "50 – 120", ""),
]


def _patient_block(pdf: Any, person_key: str, x: float, y: float, rows: list[tuple[str, str]]) -> float:
    person = FAMILY[person_key]
    lines = [
        ("Patient", person.last_first),
        ("Geburtsdatum", de_date(person.birth_date)),
        ("Geschlecht", "weiblich" if person.sex == "female" else "männlich"),
        *rows,
    ]
    pdf.setFont("Helvetica", 9)
    for i, (label, value) in enumerate(lines):
        pdf.setFont("Helvetica", 8.5)
        pdf.drawString(x, y - 12 * i, f"{label}:")
        pdf.setFont("Helvetica-Bold" if label == "Patient" else "Helvetica", 9)
        pdf.drawString(x + 92, y - 12 * i, value)
    return y - 12 * len(lines)


def _item(name: str, value: str, unit: str, reference: str, flag: str, when: date | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"name": name, "value": value, "unit": unit, "reference": reference, "flag": flag}
    if when is not None:
        item["date"] = when.isoformat()
    return item


def _lab_target(items: list[dict[str, Any]], fields: dict[str, Any], key: list[str]) -> dict[str, Any]:
    return {
        "id": "lab_values",
        "module": "labs",
        "captureKinds": ["labs.lab_report"],
        "fields": fields,
        "itemKey": key,
        "items": items,
    }


# --- (a) -------------------------------------------------------------------------------------------
def classic() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4

    lab = PROVIDERS["labor"]
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, A4, "Laborbefund")
    width, height = A4
    provider_letterhead(pdf, lab, 50, height - 60)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawRightString(width - 50, height - 62, "Laborbefund")
    pdf.setFont("Helvetica", 8.5)
    pdf.drawRightString(width - 50, height - 76, "Endbefund")
    y = _patient_block(
        pdf,
        CLASSIC_PERSON,
        50,
        height - 140,
        [
            ("Auftraggeber", PROVIDERS["hausarzt"].name),
            ("Auftragsnummer", "DEMO-260312-0417"),
            ("Probenentnahme", f"{de_date(CLASSIC_COLLECTED)} 08:15"),
            ("Befunddatum", de_date(CLASSIC_REPORTED)),
        ],
    )
    y -= 18
    columns = (50, 300, 312, 400, 520)
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(columns[0], y, "Untersuchung")
    pdf.drawRightString(columns[1], y, "Ergebnis")
    pdf.drawString(columns[2], y, "Einheit")
    pdf.drawString(columns[3], y, "Referenzbereich")
    pdf.drawString(columns[4], y, "Kennz.")
    pdf.setLineWidth(0.6)
    pdf.line(50, y - 4, width - 50, y - 4)
    y -= 18
    items: list[dict[str, Any]] = []
    for section, rows in CLASSIC_SECTIONS:
        pdf.setFont("Helvetica-Bold", 9.5)
        pdf.drawString(columns[0], y, section)
        y -= 14
        for name, value, unit, reference, flag in rows:
            pdf.setFont("Helvetica", 9)
            pdf.drawString(columns[0] + 8, y, name)
            pdf.setFont("Helvetica-Bold" if flag else "Helvetica", 9)
            pdf.drawRightString(columns[1], y, value)
            pdf.setFont("Helvetica", 9)
            pdf.drawString(columns[2], y, unit)
            pdf.drawString(columns[3], y, reference)
            pdf.drawString(columns[4], y, flag)
            items.append(_item(name, value, unit, reference, flag))
            y -= 13
        y -= 6
    pdf.line(50, y + 4, width - 50, y + 4)
    pdf.setFont("Helvetica", 8)
    notes = [
        "H = oberhalb, L = unterhalb des Referenzbereichs dieses Labors. Referenzbereiche gelten für Erwachsene.",
        "Medizinisch validiert: Dr. med. Laura Musterlabor (fiktiv). " + DEMO_LABEL + ".",
    ]
    for i, line in enumerate(notes):
        pdf.drawString(50, y - 10 - 11 * i, line)
    demo_marks(pdf, A4, 1, 1)
    pdf.showPage()
    pdf.save()
    golden = {
        "title": "Laborbefund (klassische Tabelle)",
        "person": CLASSIC_PERSON,
        "documentKind": "lab_report",
        "documentDate": CLASSIC_COLLECTED.isoformat(),
        "provider": "labor",
        "strategy": "text_layer",
        "layout": "classic",
        "targets": [
            _lab_target(
                items,
                {
                    "documentDate": CLASSIC_COLLECTED.isoformat(),
                    "reportDate": CLASSIC_REPORTED.isoformat(),
                    "labName": lab.name,
                },
                ["name"],
            )
        ],
    }
    return buffer.getvalue(), golden


# --- (b) -------------------------------------------------------------------------------------------
def cumulative() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4, landscape

    lab = PROVIDERS["labor"]
    size = landscape(A4)
    width, height = size
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, size, "Kumulativbefund")
    provider_letterhead(pdf, lab, 40, height - 50)
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawRightString(width - 40, height - 52, "Kumulativbefund")
    pdf.setFont("Helvetica", 8.5)
    pdf.drawRightString(
        width - 40, height - 66, f"Stand {de_date(CUMULATIVE_REPORTED)} · Verlauf der letzten 4 Abnahmen"
    )
    _patient_block(
        pdf,
        CUMULATIVE_PERSON,
        40,
        height - 125,
        [("Auftraggeber", PROVIDERS["hausarzt"].name), ("Auftragsnummer", "DEMO-260921-1188")],
    )
    y = height - 210
    x_name, x_unit, x_ref = 40, 210, 300
    x_dates = [430, 520, 610, 700]
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(x_name, y, "Untersuchung")
    pdf.drawString(x_unit, y, "Einheit")
    pdf.drawString(x_ref, y, "Referenz")
    for x, when in zip(x_dates, CUMULATIVE_DATES, strict=True):
        pdf.drawRightString(x + 50, y, de_date(when))
    pdf.setLineWidth(0.6)
    pdf.line(40, y - 4, width - 40, y - 4)
    y -= 17
    items: list[dict[str, Any]] = []
    for row_index, (name, unit, reference, values) in enumerate(CUMULATIVE_ROWS):
        if row_index % 2 == 1:
            pdf.saveState()
            pdf.setFillGray(0.95)
            pdf.rect(36, y - 3.5, width - 72, 13, stroke=0, fill=1)
            pdf.restoreState()
        pdf.setFont("Helvetica", 9)
        pdf.drawString(x_name, y, name)
        pdf.drawString(x_unit, y, unit)
        pdf.drawString(x_ref, y, reference)
        for x, when, cell in zip(x_dates, CUMULATIVE_DATES, values, strict=True):
            value, _, flag = cell.partition(" ")
            if value == "–":
                pdf.drawRightString(x + 40, y, "–")
                continue
            pdf.setFont("Helvetica-Bold" if flag else "Helvetica", 9)
            pdf.drawRightString(x + 40, y, value)
            pdf.setFont("Helvetica", 8)
            if flag:
                pdf.drawString(x + 44, y, flag)
            pdf.setFont("Helvetica", 9)
            items.append(_item(name, value, unit, reference, flag, when))
        y -= 14
    pdf.setFont("Helvetica", 8)
    pdf.drawString(
        40, y - 12, "H/L = außerhalb des Referenzbereichs dieses Labors · – = nicht bestimmt · " + DEMO_LABEL
    )
    demo_marks(pdf, size, 1, 1)
    pdf.showPage()
    pdf.save()
    golden = {
        "title": "Kumulativbefund (mehrere Abnahmedaten)",
        "person": CUMULATIVE_PERSON,
        "documentKind": "lab_report",
        "documentDate": CUMULATIVE_DATES[-1].isoformat(),
        "provider": "labor",
        "strategy": "text_layer",
        "layout": "cumulative",
        "targets": [
            _lab_target(items, {"reportDate": CUMULATIVE_REPORTED.isoformat(), "labName": lab.name}, ["name", "date"])
        ],
    }
    return buffer.getvalue(), golden


# --- (c) -------------------------------------------------------------------------------------------
def _scan_page_image() -> Any:
    """Render the page at 150 dpi like a sheet of paper (to be degraded afterwards)."""
    from PIL import Image, ImageDraw

    from .common import image_demo_marks, pil_font

    lab = PROVIDERS["labor"]
    person = FAMILY[SCAN_PERSON]
    width, height = 1240, 1754  # A4 at 150 dpi
    page = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(page)
    big, bold, normal, small = pil_font(34, bold=True), pil_font(21, bold=True), pil_font(21), pil_font(17)
    draw.text((100, 110), lab.name, font=big, fill=20)
    draw.text((100, 158), f"{lab.specialty} · {lab.address}", font=small, fill=40)
    draw.text((width - 100, 112), "Laborbefund", font=pil_font(40, bold=True), fill=20, anchor="ra")
    draw.text((width - 100, 170), DEMO_LABEL, font=pil_font(19, bold=True), fill=90, anchor="ra")
    draw.line((100, 205, width - 100, 205), fill=60, width=2)
    rows = [
        ("Patient", person.last_first),
        ("Geburtsdatum", de_date(person.birth_date)),
        ("Einsender", PROVIDERS["kinderarzt"].name),
        ("Abnahme", f"{de_date(SCAN_COLLECTED)} 09:40"),
        ("Befund vom", de_date(SCAN_REPORTED)),
    ]
    y = 240
    for label, value in rows:
        draw.text((100, y), f"{label}:", font=normal, fill=30)
        draw.text((330, y), value, font=bold if label == "Patient" else normal, fill=20)
        y += 34
    y += 30
    cols = (100, 560, 590, 800, 1060)
    draw.text((cols[0], y), "Untersuchung", font=bold, fill=20)
    draw.text((cols[1], y), "Ergebnis", font=bold, fill=20, anchor="ra")
    draw.text((cols[2], y), "Einheit", font=bold, fill=20)
    draw.text((cols[3], y), "Referenzbereich", font=bold, fill=20)
    draw.text((cols[4], y), "Kennz.", font=bold, fill=20)
    y += 36
    draw.line((100, y - 6, width - 100, y - 6), fill=60, width=2)
    for name, value, unit, reference, flag in SCAN_ROWS:
        draw.text((cols[0], y), name, font=normal, fill=25)
        draw.text((cols[1], y), value, font=bold if flag else normal, fill=20, anchor="ra")
        draw.text((cols[2], y), unit, font=normal, fill=25)
        draw.text((cols[3], y), reference, font=normal, fill=25)
        draw.text((cols[4], y), flag, font=normal, fill=25)
        y += 40
    y += 30
    draw.text((100, y), "Referenzbereiche altersbezogen (Kinder 6–12 Jahre).", font=small, fill=40)
    draw.text((100, y + 30), "Validiert: Dr. med. Laura Musterlabor (fiktiv)", font=small, fill=40)
    draw.text((100, height - 110), f"{DEMO_LABEL} · eingescannte Kopie · keine echten Personen", font=small, fill=60)
    image_demo_marks(page, 1.2)
    return page


def _degrade(page: Any, name: str) -> Any:
    """Scanner look: slight rotation, uneven exposure, noise, blur."""
    import numpy as np
    from PIL import Image, ImageFilter

    random = rng(name)
    rotated = page.rotate(0.85, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=246)
    array = np.asarray(rotated, dtype=np.float32)
    height, width = array.shape
    gradient = (
        np.linspace(-10, 6, width, dtype=np.float32)[None, :] + np.linspace(-4, 4, height, dtype=np.float32)[:, None]
    )
    noise = np.random.default_rng(random.randrange(2**32)).normal(0, 7.5, size=array.shape).astype(np.float32)
    degraded = np.clip(array + gradient + noise, 0, 255).astype(np.uint8)
    image = Image.fromarray(degraded).filter(ImageFilter.GaussianBlur(radius=0.6))
    return image


def scan() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader

    from .common import jpeg_bytes

    image = _degrade(_scan_page_image(), "labor-scan")
    jpeg = jpeg_bytes(image, quality=60)
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, A4, "Laborbefund (Scan)")
    pdf.drawImage(ImageReader(io.BytesIO(jpeg)), 0, 0, width=A4[0], height=A4[1])
    pdf.showPage()
    pdf.save()
    items = [_item(*row) for row in SCAN_ROWS]
    golden = {
        "title": "Laborbefund (Scan ohne Textebene)",
        "person": SCAN_PERSON,
        "documentKind": "lab_report",
        "documentDate": SCAN_COLLECTED.isoformat(),
        "provider": "labor",
        "strategy": "ocr",
        "layout": "scan",
        "notes": "Image-only PDF (150 dpi, rotated 0.85°, noise). Needs OCR or a vision model.",
        "targets": [
            _lab_target(
                items,
                {
                    "documentDate": SCAN_COLLECTED.isoformat(),
                    "reportDate": SCAN_REPORTED.isoformat(),
                    "labName": PROVIDERS["labor"].name,
                },
                ["name"],
            )
        ],
    }
    return buffer.getvalue(), golden
