"""Shared constants and helpers for the demo generator.

Everything here is fictional ("Familie Beispiel" in "Musterstadt"). The generator is deterministic: fixed
dates, seeded random numbers, reportlab ``invariant`` mode, fonts shipped with reportlab, no timestamps.
"""

from __future__ import annotations

import io
import os
import random
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

DEMO_LABEL = "DEMO – fiktive Daten"
DEMO_LABEL_ASCII = "DEMO - fiktive Daten"
SEED = 20261203  # all randomness derives from this


@dataclass(frozen=True)
class DemoPerson:
    key: str
    given: str
    family: str
    birth_date: date
    sex: str  # female | male

    @property
    def display_name(self) -> str:
        return f"{self.given} {self.family}"

    @property
    def last_first(self) -> str:
        return f"{self.family}, {self.given}"


@dataclass(frozen=True)
class DemoProvider:
    key: str
    name: str
    kind: str
    specialty: str
    street: str
    zip_code: str = "12345"
    city: str = "Musterstadt"
    phone: str = "0000 123456"
    doctor: str = ""

    @property
    def address(self) -> str:
        return f"{self.street}, {self.zip_code} {self.city}"


# Must match backend/app/modules/demo/family.py (a test checks the manifest against it).
FAMILY: dict[str, DemoPerson] = {
    p.key: p
    for p in (
        DemoPerson("mara", "Mara", "Beispiel", date(1984, 5, 14), "female"),
        DemoPerson("jonas", "Jonas", "Beispiel", date(1981, 9, 2), "male"),
        DemoPerson("lina", "Lina", "Beispiel", date(2016, 3, 21), "female"),
        DemoPerson("paul", "Paul", "Beispiel", date(2023, 11, 8), "male"),
    )
}

PROVIDERS: dict[str, DemoProvider] = {
    p.key: p
    for p in (
        DemoProvider(
            "hausarzt",
            "Hausarztpraxis am Lindenplatz",
            "praxis",
            "Allgemeinmedizin",
            "Lindenplatz 3",
            doctor="Dr. med. Erika Mustermann",
        ),
        DemoProvider("labor", "MVZ Labor Musterstadt", "labor", "Laboratoriumsmedizin", "Laborweg 7"),
        DemoProvider(
            "radiologie",
            "Radiologie am Stadtpark",
            "radiologie",
            "Radiologie",
            "Parkallee 12",
            doctor="Dr. med. Max Mustermann",
        ),
        DemoProvider(
            "kinderarzt",
            "Kinderarztpraxis Regenbogen",
            "praxis",
            "Kinder- und Jugendmedizin",
            "Regenbogenstraße 5",
            doctor="Dr. med. Petra Musterfrau",
        ),
        DemoProvider("zahnarzt", "Zahnarztpraxis am Markt", "praxis", "Zahnmedizin", "Marktplatz 2"),
        DemoProvider("apotheke", "Apotheke am Rathaus", "apotheke", "Apotheke", "Rathausstraße 1"),
    )
}


def rng(name: str) -> random.Random:
    """A deterministic random generator per document (independent of generation order)."""
    return random.Random(f"{SEED}:{name}")


def de_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def de_num(value: float, decimals: int) -> str:
    """German decimal comma, fixed decimals (``13,8``)."""
    return f"{value:.{decimals}f}".replace(".", ",")


# --- fonts -----------------------------------------------------------------------------------------
def reportlab_font_dir() -> Path:
    import reportlab

    return Path(os.path.dirname(reportlab.__file__)) / "fonts"


def pil_font(size: int, bold: bool = False, italic: bool = False) -> Any:
    """Bitstream Vera (shipped with reportlab, Latin-1 coverage incl. umlauts and µ)."""
    from PIL import ImageFont

    name = "Vera" + ("Bd" if bold and not italic else "BI" if bold and italic else "It" if italic else "") + ".ttf"
    return ImageFont.truetype(str(reportlab_font_dir() / name), size)


# --- reportlab helpers -----------------------------------------------------------------------------
def new_canvas(buffer: io.BytesIO, pagesize: tuple[float, float], title: str) -> Any:
    from reportlab.pdfgen import canvas

    pdf = canvas.Canvas(buffer, pagesize=pagesize, invariant=1, pageCompression=1)
    pdf.setTitle(f"{title} ({DEMO_LABEL})")
    pdf.setAuthor("Gesundheitsakte Demo-Generator")
    pdf.setSubject(DEMO_LABEL)
    pdf.setCreator("Gesundheitsakte demo/generate")
    pdf.setProducer("Gesundheitsakte demo/generate (reportlab)")
    return pdf


def demo_marks(pdf: Any, pagesize: tuple[float, float], page_no: int, page_count: int) -> None:
    """Grey header label, translucent diagonal watermark and footer (call last, before ``showPage``)."""
    width, height = pagesize
    pdf.saveState()
    pdf.setFillColorRGB(0.55, 0.55, 0.55, alpha=0.16)
    pdf.setFont("Helvetica-Bold", 90)
    pdf.translate(width / 2, height / 2)
    pdf.rotate(35)
    pdf.drawCentredString(0, -30, "DEMO")
    pdf.restoreState()
    pdf.saveState()
    pdf.setFillGray(0.45)
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawRightString(width - 36, height - 22, DEMO_LABEL)
    pdf.setFont("Helvetica", 7)
    pdf.drawString(36, 20, f"{DEMO_LABEL} · erzeugt für die Gesundheitsakte-Demo · keine echten Personen")
    pdf.drawRightString(width - 36, 20, f"Seite {page_no} von {page_count}")
    pdf.restoreState()


def provider_letterhead(pdf: Any, provider: DemoProvider, x: float, y: float) -> float:
    """Draw the provider block; returns the next y."""
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(x, y, provider.name)
    pdf.setFont("Helvetica", 8.5)
    lines = [provider.specialty, provider.address, f"Tel. {provider.phone} (fiktiv)"]
    if provider.doctor:
        lines.insert(0, provider.doctor)
    for i, line in enumerate(lines, start=1):
        pdf.drawString(x, y - 4 - 11 * i, line)
    return y - 4 - 11 * (len(lines) + 1)


# --- image helpers ---------------------------------------------------------------------------------
def image_demo_marks(image: Any, scale: float = 1.0) -> None:
    """Corner label + faint diagonal watermark on a PIL image (in place)."""
    from PIL import Image, ImageDraw

    width, height = image.size
    overlay = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(overlay)
    font = pil_font(int(min(width, height) * 0.28), bold=True)
    draw.text((width / 2, height / 2), "DEMO", font=font, fill=255, anchor="mm")
    overlay = overlay.rotate(28, resample=Image.Resampling.BICUBIC, center=(width / 2, height / 2))
    base = image.convert("RGB")
    tint = Image.new("RGB", (width, height), (215, 215, 215))
    mask = overlay.point(lambda v: int(v * 0.35))
    base.paste(tint, (0, 0), mask)
    draw = ImageDraw.Draw(base)
    label_font = pil_font(max(12, int(18 * scale)), bold=True)
    draw.text((width - 16, 12), DEMO_LABEL, font=label_font, fill=(110, 110, 110), anchor="ra")
    image.paste(base)


def png_bytes(image: Any, *, optimize: bool = True) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=optimize)
    return buffer.getvalue()


def jpeg_bytes(image: Any, quality: int = 82) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True, progressive=False, subsampling=2)
    return buffer.getvalue()
