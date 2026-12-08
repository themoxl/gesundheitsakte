"""Arztbrief (diagnoses with ICD-10-GM codes, medication) and an MRT report (imaging report)."""

from __future__ import annotations

import io
from datetime import date
from typing import Any

from .common import DEMO_LABEL, FAMILY, PROVIDERS, de_date, demo_marks, new_canvas, provider_letterhead

# --- Arztbrief -------------------------------------------------------------------------------------
LETTER_PERSON = "jonas"
LETTER_DATE = date(2026, 10, 14)
VISIT_DATE = date(2026, 10, 12)
# text as printed, ICD-10-GM code, certainty (G gesichert, V Verdacht, Z Zustand nach, A ausgeschlossen)
DIAGNOSES: list[tuple[str, str, str]] = [
    ("Essentielle Hypertonie", "I10.90", "G"),
    ("Gastroösophageale Refluxkrankheit ohne Ösophagitis", "K21.9", "G"),
    ("Allergie gegenüber Penicillin in der Eigenanamnese", "Z88.0", "G"),
    ("Vitamin-D-Mangel, nicht näher bezeichnet", "E55.9", "V"),
]
# name, strength, form, scheme (Mo-Mi-Ab-zN), note
LETTER_MEDICATION: list[tuple[str, str, str, str, str]] = [
    ("Ramipril", "5 mg", "Tablette", "1-0-0-0", "Dauermedikation"),
    ("Pantoprazol", "20 mg", "magensaftresistente Tablette", "1-0-0-0", "vor dem Frühstück"),
    ("Ibuprofen", "400 mg", "Filmtablette", "bei Bedarf", "bei Schmerzen"),
]


def _wrap(pdf: Any, text: str, x: float, y: float, width: float, font: str = "Helvetica", size: float = 10) -> float:
    from reportlab.lib.utils import simpleSplit

    pdf.setFont(font, size)
    for line in simpleSplit(text, font, size, width):
        pdf.drawString(x, y, line)
        y -= size * 1.35
    return y


def _address_block(pdf: Any, person_key: str, x: float, y: float) -> None:
    person = FAMILY[person_key]
    pdf.setFont("Helvetica", 7)
    pdf.drawString(x, y + 14, "Hausarztpraxis am Lindenplatz · Lindenplatz 3 · 12345 Musterstadt")
    pdf.setFont("Helvetica", 10)
    for i, line in enumerate(
        [("Herrn" if person.sex == "male" else "Frau"), person.display_name, "Beispielweg 8", "12345 Musterstadt"]
    ):
        pdf.drawString(x, y - 13 * i, line)


def arztbrief() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4

    practice = PROVIDERS["hausarzt"]
    person = FAMILY[LETTER_PERSON]
    width, height = A4
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, A4, "Arztbrief")
    provider_letterhead(pdf, practice, width - 250, height - 60)
    _address_block(pdf, LETTER_PERSON, 60, height - 150)
    pdf.setFont("Helvetica", 10)
    pdf.drawRightString(width - 60, height - 215, f"Musterstadt, {de_date(LETTER_DATE)}")
    y = height - 250
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(60, y, "Arztbrief / Befundbericht (Patientenkopie)")
    y -= 18
    y = _wrap(
        pdf,
        f"Patient: {person.display_name}, geb. {de_date(person.birth_date)} · Vorstellung am {de_date(VISIT_DATE)}",
        60,
        y,
        width - 120,
        size=9.5,
    )
    y -= 8
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(60, y, "Diagnosen:")
    y -= 15
    for text, code, certainty in DIAGNOSES:
        pdf.setFont("Helvetica", 10)
        pdf.drawString(72, y, f"– {text}")
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawRightString(width - 60, y, f"{code} {certainty}")
        y -= 14
    y -= 8
    sections = [
        (
            "Anamnese:",
            "Herr Beispiel stellt sich zur Kontrolle der bekannten Hypertonie vor. Gelegentliches Sodbrennen nach "
            "späten Mahlzeiten. Keine Brustschmerzen, keine Atemnot. Bekannte Penicillinallergie (Urtikaria).",
        ),
        (
            "Befund:",
            "Guter Allgemeinzustand. Blutdruck 142/91 mmHg (sitzend, rechts), Puls 72/min, regelmäßig. "
            "Gewicht 86 kg, Größe 182 cm. Herz und Lunge auskultatorisch unauffällig.",
        ),
        (
            "Beurteilung:",
            "Blutdruck in der Praxis leicht erhöht, die häuslichen Messwerte der letzten Wochen liegen niedriger. "
            "Der Vitamin-D-Spiegel wird bei der nächsten Blutentnahme bestimmt.",
        ),
    ]
    for title, text in sections:
        pdf.setFont("Helvetica-Bold", 10.5)
        pdf.drawString(60, y, title)
        y = _wrap(pdf, text, 60, y - 14, width - 120) - 6
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(60, y, "Aktuelle Medikation:")
    y -= 15
    for name, strength, form, scheme, note in LETTER_MEDICATION:
        pdf.setFont("Helvetica", 10)
        pdf.drawString(72, y, f"{name} {strength} {form}")
        pdf.drawString(330, y, scheme)
        pdf.drawString(420, y, note)
        y -= 14
    y -= 8
    y = _wrap(
        pdf,
        "Procedere: Blutdruck-Tagebuch weiterführen, Wiedervorstellung in drei Monaten mit Laborkontrolle.",
        60,
        y,
        width - 120,
    )
    y -= 20
    pdf.setFont("Helvetica", 10)
    pdf.drawString(60, y, "Mit freundlichen Grüßen")
    pdf.drawString(60, y - 30, f"{practice.doctor} (fiktiv)")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(60, y - 42, f"Fachärztin für Allgemeinmedizin · {DEMO_LABEL}")
    demo_marks(pdf, A4, 1, 1)
    pdf.showPage()
    pdf.save()
    golden = {
        "title": "Arztbrief Hausarztpraxis",
        "person": LETTER_PERSON,
        "documentKind": "letter",
        "documentDate": LETTER_DATE.isoformat(),
        "provider": "hausarzt",
        "strategy": "text_layer",
        "targets": [
            {
                "id": "diagnoses",
                "module": "conditions",
                "captureKinds": ["conditions.arztbrief"],
                "fields": {"documentDate": LETTER_DATE.isoformat(), "provider": practice.name},
                "itemKey": ["icd10"],
                "items": [{"name": text, "icd10": code, "certainty": certainty} for text, code, certainty in DIAGNOSES],
            },
            {
                "id": "medications",
                "module": "medications",
                "captureKinds": [],
                "fields": {},
                "itemKey": ["name"],
                "items": [
                    {"name": name, "strength": strength, "form": form, "dosage": scheme}
                    for name, strength, form, scheme, _note in LETTER_MEDICATION
                ],
            },
        ],
    }
    return buffer.getvalue(), golden


# --- MRT-Befund ------------------------------------------------------------------------------------
MRT_PERSON = "mara"
MRT_DATE = date(2026, 6, 18)
MRT_TITLE = "MRT des rechten Kniegelenks (nativ)"
MRT_IMPRESSION = [
    "Horizontaler Riss im Hinterhorn des Innenmeniskus mit Kontakt zur Unterfläche.",
    "Geringer Gelenkerguss.",
    "Kreuz- und Seitenbänder intakt, kein Knochenmarködem.",
]


def mrt_befund() -> tuple[bytes, dict[str, Any]]:
    from reportlab.lib.pagesizes import A4

    radiology = PROVIDERS["radiologie"]
    person = FAMILY[MRT_PERSON]
    width, height = A4
    buffer = io.BytesIO()
    pdf = new_canvas(buffer, A4, "MRT-Befund")
    provider_letterhead(pdf, radiology, 60, height - 60)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawRightString(width - 60, height - 62, "Radiologischer Befund")
    pdf.setFont("Helvetica", 9)
    rows = [
        ("Patientin", f"{person.last_first}, geb. {de_date(person.birth_date)}"),
        ("Untersuchung", MRT_TITLE),
        ("Untersuchungsdatum", de_date(MRT_DATE)),
        ("Überweisung", PROVIDERS["hausarzt"].name),
        ("Gerät", "1,5 Tesla (fiktiv)"),
    ]
    y = height - 150
    for label, value in rows:
        pdf.setFont("Helvetica", 9)
        pdf.drawString(60, y, f"{label}:")
        pdf.setFont("Helvetica-Bold" if label in ("Patientin", "Untersuchung") else "Helvetica", 9.5)
        pdf.drawString(170, y, value)
        y -= 13
    y -= 12
    sections = [
        (
            "Klinische Angaben",
            "Belastungsabhängige Schmerzen am rechten Knie medial seit einer Sportverletzung vor sechs Wochen.",
        ),
        (
            "Technik",
            "PD-gewichtete fettgesättigte Sequenzen in drei Ebenen, T1 koronar. Kein Kontrastmittel.",
        ),
        (
            "Befund",
            "Im Hinterhorn des Innenmeniskus horizontal verlaufende, die Unterfläche erreichende Signalanhebung. "
            "Außenmeniskus regelrecht. Vorderes und hinteres Kreuzband durchgehend abgrenzbar, Seitenbänder intakt. "
            "Geringer Gelenkerguss im Recessus suprapatellaris. Knorpel femorotibial und retropatellar ohne "
            "umschriebenen Defekt. Kein Knochenmarködem. Keine Baker-Zyste.",
        ),
    ]
    for title, text in sections:
        pdf.setFont("Helvetica-Bold", 10.5)
        pdf.drawString(60, y, f"{title}:")
        y = _wrap(pdf, text, 60, y - 14, width - 120) - 8
    pdf.setFont("Helvetica-Bold", 10.5)
    pdf.drawString(60, y, "Beurteilung:")
    y -= 14
    for i, line in enumerate(MRT_IMPRESSION, start=1):
        y = _wrap(pdf, f"{i}. {line}", 60, y, width - 120)
    y -= 26
    pdf.setFont("Helvetica", 10)
    pdf.drawString(60, y, f"{radiology.doctor} (fiktiv), Facharzt für Radiologie")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(60, y - 12, f"Elektronisch freigegeben am {de_date(MRT_DATE)} · {DEMO_LABEL}")
    demo_marks(pdf, A4, 1, 1)
    pdf.showPage()
    pdf.save()
    golden = {
        "title": "MRT-Befund Knie",
        "person": MRT_PERSON,
        "documentKind": "imaging_report",
        "documentDate": MRT_DATE.isoformat(),
        "provider": "radiologie",
        "strategy": "text_layer",
        "targets": [
            {
                "id": "procedure",
                "module": "procedures",
                "captureKinds": ["procedures.befund"],
                "fields": {
                    "date": MRT_DATE.isoformat(),
                    "procedureKind": "mri",
                    "title": MRT_TITLE,
                    "region": "Kniegelenk rechts",
                    "provider": radiology.name,
                    "impression": " ".join(MRT_IMPRESSION),
                },
                "fieldMatch": {"title": "fuzzy", "region": "fuzzy", "impression": "fuzzy"},
                "itemKey": [],
                "items": [],
            }
        ],
    }
    return buffer.getvalue(), golden
