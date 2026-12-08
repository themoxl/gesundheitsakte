"""Bundeseinheitlicher Medikationsplan (BMP) as PDF with a DataMatrix carrying KBV XML v2.8 (Anlage 3).

The XML is compact (no declaration, no whitespace), encoded as ISO-8859-1 and at most 1400 bytes.
Elements: ``MP`` (v=028, U=instance id, l=language), ``P`` (patient), ``A`` (issuer), ``O`` (parameters),
``S`` (section, ``c`` = heading code: 412 Dauermedikation, 411 Bedarfsmedikation), ``M`` (medication: ``p``
PZN or ``a`` name + ``W`` active ingredient, ``f`` dosage form code, ``m``/``d``/``v``/``h`` morning/noon/
evening/night, ``t`` free dosage text, ``du`` dosage unit code (1 = Stück), ``i`` hint, ``r`` reason).
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from xml.sax.saxutils import quoteattr

from .barcodes import draw_datamatrix_pdf, make_pzn
from .common import DEMO_LABEL, FAMILY, PROVIDERS, de_date, demo_marks, new_canvas

BMP_PERSON = "jonas"
BMP_PRINTED = datetime(2026, 10, 14, 10, 30, 0)
MAX_BYTES = 1400

PZN_RAMIPRIL = make_pzn("9999001")  # fictional, valid check digit
PZN_PANTOPRAZOL = make_pzn("9999002")
PZN_IBUPROFEN_OTC = make_pzn("9999003")


@dataclass(frozen=True)
class PlanEntry:
    section: str  # "412" Dauermedikation | "411" Bedarfsmedikation
    ingredient: str
    trade_name: str  # as printed (fictional)
    strength: str
    form: str  # printed form
    form_code: str  # IFA dosage form code
    morning: str = ""
    noon: str = ""
    evening: str = ""
    night: str = ""
    free_dosage: str = ""
    unit: str = "Stück"
    unit_code: str = "1"
    hint: str = ""
    reason: str = ""
    pzn: str | None = None


ENTRIES = [
    PlanEntry(
        "412",
        "Ramipril",
        "Ramipril DEMO 5 mg",
        "5 mg",
        "Tabl",
        "TAB",
        morning="1",
        reason="Blutdruck",
        pzn=PZN_RAMIPRIL,
    ),
    PlanEntry(
        "412",
        "Pantoprazol",
        "Pantoprazol DEMO 20 mg",
        "20 mg",
        "msr. Tabl",
        "TMR",
        morning="1",
        hint="vor dem Frühstück",
        reason="Magen",
        pzn=PZN_PANTOPRAZOL,
    ),
    PlanEntry(
        "411",
        "Ibuprofen",
        "Ibuprofen DEMO 400 mg",
        "400 mg",
        "Filmtabl",
        "FTA",
        free_dosage="bei Bedarf",
        hint="zum Essen",
        reason="Schmerzen",
    ),
]
SECTION_TITLES = {"412": "Dauermedikation", "411": "Bedarfsmedikation"}


def _attrs(**values: str | None) -> str:
    return "".join(f" {key}={quoteattr(value)}" for key, value in values.items() if value)


def bmp_xml() -> str:
    person = FAMILY[BMP_PERSON]
    practice = PROVIDERS["hausarzt"]
    instance = hashlib.sha256(b"gesundheitsakte-demo-bmp-jonas").hexdigest()[:32].upper()
    parts = [f"<MP{_attrs(v='028', U=instance, l='de-DE')}>"]
    parts.append(f"<P{_attrs(g=person.given, f=person.family, b=person.birth_date.strftime('%Y%m%d'), s='M')}/>")
    parts.append(
        "<A"
        + _attrs(
            n=practice.name,
            s=practice.street,
            z=practice.zip_code,
            c=practice.city,
            p=practice.phone,
            e="praxis@lindenplatz.example",
            t=BMP_PRINTED.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        + "/>"
    )
    parts.append(f"<O{_attrs(ai='Penicillin', w='86', h='182')}/>")
    for section in ("412", "411"):
        parts.append(f'<S c="{section}">')
        for entry in (e for e in ENTRIES if e.section == section):
            attrs = _attrs(
                p=entry.pzn,
                a=None if entry.pzn else entry.trade_name,
                f=entry.form_code,
                m=entry.morning,
                d=entry.noon,
                v=entry.evening,
                h=entry.night,
                t=entry.free_dosage,
                du=entry.unit_code,
                i=entry.hint,
                r=entry.reason,
            )
            if entry.pzn:
                parts.append(f"<M{attrs}/>")
            else:
                parts.append(f"<M{attrs}><W{_attrs(w=entry.ingredient, s=entry.strength)}/></M>")
        parts.append("</S>")
    parts.append("</MP>")
    xml = "".join(parts)
    data = xml.encode("iso-8859-1")
    if len(data) > MAX_BYTES:
        raise ValueError(f"BMP XML too long ({len(data)} bytes)")
    return xml


def medikationsplan() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4, landscape

    person = FAMILY[BMP_PERSON]
    practice = PROVIDERS["hausarzt"]
    size = landscape(A4)
    width, height = size
    xml = bmp_xml()
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, size, "Medikationsplan")
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(40, height - 58, "Medikationsplan")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(40, height - 76, "Seite 1 von 1")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(230, height - 50, f"für: {person.display_name}")
    pdf.drawString(230, height - 64, f"geb. am: {de_date(person.birth_date)}")
    pdf.setFont("Helvetica", 9)
    pdf.drawString(430, height - 50, f"ausgedruckt von: {practice.name}")
    pdf.drawString(430, height - 62, f"{practice.address} · Tel. {practice.phone}")
    pdf.drawString(430, height - 74, f"ausgedruckt am: {de_date(BMP_PRINTED.date())}")
    rows, cols = draw_datamatrix_pdf(pdf, xml, width - 40 - 92, height - 40 - 92, 92)
    y = height - 172
    columns = [
        (40, "Wirkstoff"),
        (130, "Handelsname"),
        (270, "Stärke"),
        (325, "Form"),
        (380, "mor-\ngens"),
        (415, "mit-\ntags"),
        (450, "abends"),
        (492, "zur\nNacht"),
        (530, "Einheit"),
        (580, "Hinweise"),
        (700, "Grund"),
    ]
    pdf.setFillGray(0.9)
    pdf.rect(36, y - 8, width - 72, 30, stroke=0, fill=1)
    pdf.setFillGray(0)
    pdf.setFont("Helvetica-Bold", 8.5)
    for x, label in columns:
        for li, part in enumerate(label.split("\n")):
            pdf.drawString(x, y + 10 - 10 * li, part)
    y -= 26
    for section in ("412", "411"):
        pdf.setFont("Helvetica-Bold", 9.5)
        pdf.drawString(40, y, SECTION_TITLES[section])
        y -= 16
        for entry in (e for e in ENTRIES if e.section == section):
            pdf.setFont("Helvetica", 9)
            values = [
                entry.ingredient,
                entry.trade_name,
                entry.strength,
                entry.form,
                entry.morning,
                entry.noon,
                entry.evening,
                entry.night,
                entry.unit,
                entry.hint,
                entry.reason,
            ]
            if entry.free_dosage:
                values[4:8] = ["", "", "", ""]
                pdf.drawString(380, y, entry.free_dosage)
            for (x, _label), value in zip(columns, values, strict=True):
                if value:
                    pdf.drawString(x + (8 if 380 <= x < 530 else 0), y, value)
            pdf.setLineWidth(0.3)
            pdf.line(36, y - 5, width - 36, y - 5)
            y -= 18
        y -= 6
    pdf.setFont("Helvetica", 9)
    pdf.drawString(40, y - 10, "Allergien/Unverträglichkeiten: Penicillin · Gewicht: 86 kg · Größe: 182 cm")
    pdf.setFont("Helvetica", 7.5)
    pdf.drawString(
        40,
        y - 26,
        f"Bundeseinheitlicher Medikationsplan (Darstellung angelehnt an KBV Anlage 3, v2.8) · {DEMO_LABEL} · "
        "fiktive PZN mit gültiger Prüfziffer",
    )
    demo_marks(pdf, size, 1, 1)
    pdf.showPage()
    pdf.save()
    xml_bytes = xml.encode("iso-8859-1")
    golden = {
        "title": "Bundeseinheitlicher Medikationsplan mit DataMatrix",
        "person": BMP_PERSON,
        "documentKind": "medication_plan",
        "documentDate": BMP_PRINTED.date().isoformat(),
        "provider": "hausarzt",
        "strategy": "barcode",
        "barcodes": [
            {
                "symbology": "datamatrix",
                "format": "bmp",
                "version": "028",
                "encoding": "iso-8859-1",
                "bytes": len(xml_bytes),
                "symbolSize": [rows, cols],
                "payload": xml,
            }
        ],
        "targets": [
            {
                "id": "medication_plan",
                "module": "medications",
                "captureKinds": ["medications.plan_photo"],
                "fields": {
                    "patientName": person.display_name,
                    "patientBirthDate": person.birth_date.isoformat(),
                    "issuer": practice.name,
                    "issuedAt": BMP_PRINTED.strftime("%Y-%m-%dT%H:%M:%S"),
                },
                "itemKey": ["name"],
                "items": [
                    {
                        "name": entry.ingredient,
                        "tradeName": entry.trade_name,
                        "pzn": entry.pzn or "",
                        "strength": entry.strength,
                        "formCode": entry.form_code,
                        "morning": entry.morning,
                        "noon": entry.noon,
                        "evening": entry.evening,
                        "night": entry.night,
                        "dosageText": entry.free_dosage,
                        "unit": entry.unit,
                        "hint": entry.hint,
                        "reason": entry.reason,
                        "section": SECTION_TITLES[entry.section],
                        "asNeeded": entry.section == "411",
                    }
                    for entry in ENTRIES
                ],
            }
        ],
    }
    return buffer.getvalue(), golden
