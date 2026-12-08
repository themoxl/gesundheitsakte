"""Photos of paper records: a vaccination booklet page (Impfbuch) and an allergy passport (Allergiepass)."""

from __future__ import annotations

from datetime import date
from typing import Any

from .common import DEMO_LABEL, FAMILY, PROVIDERS, de_date, image_demo_marks, jpeg_bytes, pil_font, rng

# --- Impfbuch --------------------------------------------------------------------------------------
IMPF_PERSON = "paul"
HEXA = ["Tetanus", "Diphtherie", "Pertussis", "Poliomyelitis", "Hib", "Hepatitis B"]
# date, product (as printed on the sticker), batch, targets
VACCINATIONS: list[tuple[date, str, str, list[str]]] = [
    (date(2024, 1, 8), "Hexavalent-Impfstoff DEMO", "HX24A01", HEXA),
    (date(2024, 1, 8), "Pneumokokken-Konjugat DEMO", "PC24A07", ["Pneumokokken"]),
    (date(2024, 3, 11), "Hexavalent-Impfstoff DEMO", "HX24B12", HEXA),
    (date(2024, 3, 11), "Pneumokokken-Konjugat DEMO", "PC24B03", ["Pneumokokken"]),
    (date(2024, 11, 18), "Hexavalent-Impfstoff DEMO", "HX24K30", HEXA),
    (date(2024, 11, 18), "MMR-V-Impfstoff DEMO", "MV24K05", ["Masern", "Mumps", "Röteln", "Varizellen"]),
    (date(2025, 1, 14), "Meningokokken-C-Impfstoff DEMO", "MC25A02", ["Meningokokken C"]),
    (date(2025, 2, 17), "MMR-V-Impfstoff DEMO", "MV25B11", ["Masern", "Mumps", "Röteln", "Varizellen"]),
]


def _photo_effect(image: Any, name: str, angle: float) -> Any:
    """Turn a flat render into a 'phone photo': table background, rotation, light falloff, noise."""
    import numpy as np
    from PIL import Image, ImageFilter

    random = rng(name)
    margin = 70
    canvas = Image.new("RGB", (image.width + 2 * margin, image.height + 2 * margin), (92, 84, 76))
    canvas.paste(image, (margin, margin))
    canvas = canvas.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(92, 84, 76))
    array = np.asarray(canvas, dtype=np.float32)
    height, width, _ = array.shape
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    cx, cy = width * 0.45, height * 0.42
    falloff = 1.0 - 0.18 * (((xx - cx) / width) ** 2 + ((yy - cy) / height) ** 2) * 4
    noise = np.random.default_rng(random.randrange(2**32)).normal(0, 4.0, size=array.shape).astype(np.float32)
    array = np.clip(array * falloff[..., None] + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(array).filter(ImageFilter.GaussianBlur(radius=0.5))


def _stamp(draw: Any, x: int, y: int, provider_key: str) -> None:
    provider = PROVIDERS[provider_key]
    color = (52, 72, 150)
    draw.rounded_rectangle((x, y, x + 300, y + 74), radius=8, outline=color, width=3)
    draw.text((x + 150, y + 16), provider.name, font=pil_font(17, bold=True), fill=color, anchor="ma")
    draw.text((x + 150, y + 42), provider.address, font=pil_font(13), fill=color, anchor="ma")


def _signature(draw: Any, x: int, y: int, seed: str) -> None:
    random = rng(seed)
    points = [(x + i * 14, y + random.randint(-9, 9)) for i in range(12)]
    draw.line(points, fill=(30, 30, 60), width=3, joint="curve")


def impfbuch() -> tuple[bytes, dict[str, Any]]:
    from PIL import Image, ImageDraw

    person = FAMILY[IMPF_PERSON]
    width, height = 1600, 1240
    page = Image.new("RGB", (width, height), (247, 243, 230))
    draw = ImageDraw.Draw(page)
    ink = (40, 40, 40)
    draw.text((60, 40), "Schutzimpfungen – Standardimpfungen", font=pil_font(34, bold=True), fill=ink)
    draw.text(
        (60, 92), f"Name: {person.display_name}     geb. am: {de_date(person.birth_date)}", font=pil_font(24), fill=ink
    )
    cols = [60, 250, 760, 1150, width - 60]
    top = 150
    row_h = 118
    headers = ["Datum", "Impfstoff / Chargen-Nr.", "Impfung gegen", "Stempel und Unterschrift des Arztes"]
    draw.rectangle((cols[0], top, cols[-1], top + 50), outline=ink, width=2)
    for i, label in enumerate(headers):
        draw.text((cols[i] + 10, top + 14), label, font=pil_font(18, bold=True), fill=ink)
    for x in cols[1:-1]:
        draw.line((x, top, x, top + 50 + row_h * len(VACCINATIONS)), fill=ink, width=2)
    hand = (28, 38, 90)
    for index, (when, product, batch, targets) in enumerate(VACCINATIONS):
        y0 = top + 50 + row_h * index
        draw.rectangle((cols[0], y0, cols[-1], y0 + row_h), outline=ink, width=2)
        draw.text((cols[0] + 12, y0 + 42), de_date(when), font=pil_font(24, italic=True), fill=hand)
        # sticker
        sx, sy = cols[1] + 14, y0 + 14
        draw.rectangle((sx, sy, sx + 470, sy + 88), fill=(255, 255, 255), outline=(150, 150, 150), width=2)
        draw.text((sx + 12, sy + 10), product, font=pil_font(21, bold=True), fill=ink)
        draw.text((sx + 12, sy + 42), f"Ch.-B.: {batch}", font=pil_font(20), fill=ink)
        draw.text((sx + 458, sy + 66), "DEMO", font=pil_font(13, bold=True), fill=(120, 120, 120), anchor="rm")
        # targets (two lines max)
        text = ", ".join(targets)
        lines = [text] if len(text) <= 30 else [", ".join(targets[:3]) + ",", ", ".join(targets[3:])]
        for li, line in enumerate(lines):
            draw.text((cols[2] + 12, y0 + 30 + 30 * li), line, font=pil_font(19, italic=True), fill=hand)
        _stamp(draw, cols[3] + 14, y0 + 20, "kinderarzt")
        _signature(draw, cols[3] + 330, y0 + 60, f"sig-{index}")
    draw.text(
        (60, height - 46), f"{DEMO_LABEL} · fiktive Impfstoffe und Chargen", font=pil_font(17), fill=(110, 110, 110)
    )
    image_demo_marks(page, 1.3)
    photo = _photo_effect(page, "impfbuch", -1.4)
    golden = {
        "title": "Impfbuch-Seite (Foto)",
        "person": IMPF_PERSON,
        "documentKind": "vaccination_record",
        "documentDate": VACCINATIONS[-1][0].isoformat(),
        "provider": "kinderarzt",
        "strategy": "vision",
        "notes": "JPEG photo, rotated -1.4°, handwritten-style dates. Needs OCR or a vision model.",
        "targets": [
            {
                "id": "immunizations",
                "module": "immunizations",
                "captureKinds": ["immunizations.impfbuch_page"],
                "fields": {},
                "itemKey": ["date", "batch"],
                "items": [
                    {
                        "date": when.isoformat(),
                        "product": product,
                        "batch": batch,
                        "targets": targets,
                        "provider": PROVIDERS["kinderarzt"].name,
                    }
                    for when, product, batch, targets in VACCINATIONS
                ],
                "fieldMatch": {"product": "fuzzy", "provider": "fuzzy"},
            }
        ],
    }
    return jpeg_bytes(photo, quality=80), golden


# --- Allergiepass ----------------------------------------------------------------------------------
ALLERGY_PERSON = "jonas"
ALLERGY_ISSUED = date(2021, 8, 20)
# substance (as printed), reaction, verification, date (YYYY-MM)
ALLERGIES: list[tuple[str, str, str, str]] = [
    ("Penicilline (Amoxicillin)", "Urtikaria, Juckreiz", "Hauttest", "2019-05"),
    ("Wespengift", "starke Schwellung an der Stichstelle", "IgE-Bestimmung", "2021-08"),
    ("Birkenpollen", "Rhinitis, Konjunktivitis", "Prick-Test", "2015-03"),
]


def allergiepass() -> tuple[bytes, dict[str, Any]]:
    from PIL import Image, ImageDraw

    person = FAMILY[ALLERGY_PERSON]
    practice = PROVIDERS["hausarzt"]
    width, height = 1500, 1000
    card = Image.new("RGB", (width, height), (255, 252, 246))
    draw = ImageDraw.Draw(card)
    band = (196, 120, 60)
    draw.rectangle((0, 44, width, 154), fill=band)
    draw.text((50, 70), "Allergiepass", font=pil_font(48, bold=True), fill=(255, 255, 255))
    draw.text((width - 50, 88), "Bitte stets mit sich führen", font=pil_font(20), fill=(255, 255, 255), anchor="ra")
    ink = (35, 35, 35)
    draw.text((50, 184), f"Name: {person.display_name}", font=pil_font(26, bold=True), fill=ink)
    draw.text((50, 226), f"Geburtsdatum: {de_date(person.birth_date)}", font=pil_font(24), fill=ink)
    cols = [50, 520, 960, 1230, width - 50]
    top = 290
    labels = ["Allergen / Auslöser", "Reaktion", "Nachweis", "Datum"]
    draw.rectangle((cols[0], top, cols[-1], top + 48), fill=(240, 228, 214), outline=ink, width=2)
    for i, label in enumerate(labels):
        draw.text((cols[i] + 12, top + 12), label, font=pil_font(20, bold=True), fill=ink)
    hand = (28, 38, 90)
    for index, (substance, reaction, verification, month) in enumerate(ALLERGIES):
        y0 = top + 48 + 96 * index
        draw.rectangle((cols[0], y0, cols[-1], y0 + 96), outline=ink, width=2)
        draw.text((cols[0] + 12, y0 + 34), substance, font=pil_font(23, bold=True), fill=hand)
        reaction_lines = (
            [reaction]
            if len(reaction) <= 26
            else [reaction[:22].rsplit(" ", 1)[0], reaction[len(reaction[:22].rsplit(" ", 1)[0]) + 1 :]]
        )
        for li, line in enumerate(reaction_lines):
            draw.text((cols[1] + 12, y0 + 22 + 30 * li), line, font=pil_font(21, italic=True), fill=hand)
        draw.text((cols[2] + 12, y0 + 34), verification, font=pil_font(21, italic=True), fill=hand)
        year, mon = month.split("-")
        draw.text((cols[3] + 12, y0 + 34), f"{mon}/{year}", font=pil_font(22, italic=True), fill=hand)
    for x in cols[1:-1]:
        draw.line((x, top, x, top + 48 + 96 * len(ALLERGIES)), fill=ink, width=2)
    y = top + 48 + 96 * len(ALLERGIES) + 40
    draw.text((50, y), f"Ausgestellt am {de_date(ALLERGY_ISSUED)}", font=pil_font(22), fill=ink)
    _stamp(draw, 50, y + 40, "hausarzt")
    _signature(draw, 400, y + 80, "sig-allergy")
    draw.text(
        (width - 50, height - 40), f"{practice.doctor} (fiktiv)", font=pil_font(18), fill=(90, 90, 90), anchor="ra"
    )
    image_demo_marks(card, 1.3)
    photo = _photo_effect(card, "allergiepass", 1.1)
    golden = {
        "title": "Allergiepass (Foto)",
        "person": ALLERGY_PERSON,
        "documentKind": "allergy_pass",
        "documentDate": ALLERGY_ISSUED.isoformat(),
        "provider": "hausarzt",
        "strategy": "vision",
        "targets": [
            {
                "id": "allergies",
                "module": "allergies",
                "captureKinds": ["allergies.allergiepass"],
                "fields": {"issueDate": ALLERGY_ISSUED.isoformat(), "provider": practice.name},
                "itemKey": ["substance"],
                "items": [
                    {"substance": substance, "reaction": reaction, "verification": verification, "since": month}
                    for substance, reaction, verification, month in ALLERGIES
                ],
                "fieldMatch": {"reaction": "fuzzy", "substance": "fuzzy"},
            }
        ],
    }
    return jpeg_bytes(photo, quality=80), golden
