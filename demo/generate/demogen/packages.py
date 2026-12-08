"""Medication package images: an Rx pack with an IFA securPharm DataMatrix and an OTC pack with Code 39."""

from __future__ import annotations

from datetime import date
from typing import Any

from .barcodes import (
    code39_pzn_text,
    ifa_payload,
    make_ppn,
    parse_ifa_payload,
    render_code39,
    render_datamatrix,
)
from .bmp import PZN_IBUPROFEN_OTC, PZN_RAMIPRIL
from .common import DEMO_LABEL, image_demo_marks, pil_font, png_bytes

RX_PERSON = "jonas"
RX_BATCH = "DEMO2611A"
RX_EXPIRY = date(2029, 5, 31)
RX_SERIAL = "DEMO7F3K9Q2X"

OTC_PERSON = "mara"
OTC_BATCH = "DEMO2503"
OTC_EXPIRY_PRINTED = "03/2028"


def _panel(width: int, height: int, band: tuple[int, int, int]) -> tuple[Any, Any]:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (width, height), (238, 240, 243))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (30, 30, width - 30, height - 30), radius=26, fill=(255, 255, 255), outline=(180, 184, 190), width=3
    )
    draw.rectangle((32, 120, width - 32, 190), fill=band)
    return image, draw


def rx_package() -> tuple[bytes, dict[str, Any]]:
    payload = ifa_payload(PZN_RAMIPRIL, RX_BATCH, RX_EXPIRY, RX_SERIAL)
    image, draw = _panel(1400, 820, (48, 112, 160))
    ink = (30, 32, 36)
    draw.text((70, 56), "Ramipril DEMO 5 mg", font=pil_font(46, bold=True), fill=ink)
    draw.text((72, 136), "100 Tabletten · Wirkstoff: Ramipril", font=pil_font(28, bold=True), fill=(255, 255, 255))
    draw.text((72, 220), "Verschreibungspflichtig", font=pil_font(24, bold=True), fill=ink)
    draw.text((72, 260), "Zum Einnehmen. Packungsbeilage beachten.", font=pil_font(22), fill=ink)
    draw.text((72, 296), "Demo Pharma GmbH · Musterstadt (fiktiver Hersteller)", font=pil_font(20), fill=(90, 90, 90))
    symbol = render_datamatrix(payload, module=9, quiet=2)
    sx, sy = 1400 - 90 - symbol.width, 400
    image.paste(symbol.convert("RGB"), (sx, sy))
    lines = [
        f"PZN: {PZN_RAMIPRIL}",
        f"SN: {RX_SERIAL}",
        f"Ch.-B.: {RX_BATCH}",
        f"Verw. bis: {RX_EXPIRY:%m/%Y}",
    ]
    for i, line in enumerate(lines):
        draw.text((72, 420 + 46 * i), line, font=pil_font(28), fill=ink)
    draw.text((72, 720), DEMO_LABEL + " · fiktive PZN mit gültiger Prüfziffer", font=pil_font(18), fill=(110, 110, 110))
    image_demo_marks(image, 1.2)
    # paste the symbol again so the watermark never touches the code
    image.paste(symbol.convert("RGB"), (sx, sy))
    parsed = parse_ifa_payload(payload)
    golden = {
        "title": "Arzneimittelpackung (Rx) mit securPharm-DataMatrix",
        "person": RX_PERSON,
        "documentKind": "photo",
        "documentDate": None,
        "provider": None,
        "strategy": "barcode",
        "barcodes": [
            {
                "symbology": "datamatrix",
                "format": "ifa",
                "payload": payload,
                "dataIdentifiers": parsed,
                "pzn": PZN_RAMIPRIL,
                "ppn": make_ppn(PZN_RAMIPRIL),
                "batch": RX_BATCH,
                "expiry": RX_EXPIRY.isoformat(),
                "serial": RX_SERIAL,
                "geometry": {"x": sx, "y": sy, "module": 9, "quiet": 2, "width": symbol.width},
            }
        ],
        "targets": [
            {
                "id": "package",
                "module": "pharmacy",
                "captureKinds": ["pharmacy.package_photo"],
                "fields": {
                    "name": "Ramipril DEMO 5 mg",
                    "pzn": PZN_RAMIPRIL,
                    "batch": RX_BATCH,
                    "expiry": RX_EXPIRY.isoformat(),
                    "serial": RX_SERIAL,
                    "quantity": "100 Tabletten",
                },
                "fieldMatch": {"name": "fuzzy", "quantity": "fuzzy"},
                "itemKey": [],
                "items": [],
            }
        ],
    }
    return png_bytes(image), golden


def otc_package() -> tuple[bytes, dict[str, Any]]:
    text = code39_pzn_text(PZN_IBUPROFEN_OTC)
    image, draw = _panel(1400, 820, (196, 92, 52))
    ink = (30, 32, 36)
    draw.text((70, 56), "Ibuprofen DEMO 400 mg", font=pil_font(46, bold=True), fill=ink)
    draw.text((72, 136), "20 Filmtabletten · Wirkstoff: Ibuprofen", font=pil_font(28, bold=True), fill=(255, 255, 255))
    draw.text((72, 220), "Apothekenpflichtig", font=pil_font(24, bold=True), fill=ink)
    draw.text((72, 260), "Bei Schmerzen und Fieber. Packungsbeilage beachten.", font=pil_font(22), fill=ink)
    draw.text((72, 296), "Demo Pharma GmbH · Musterstadt (fiktiver Hersteller)", font=pil_font(20), fill=(90, 90, 90))
    draw.text((72, 420), f"Ch.-B.: {OTC_BATCH}", font=pil_font(28), fill=ink)
    draw.text((72, 466), f"Verw. bis: {OTC_EXPIRY_PRINTED}", font=pil_font(28), fill=ink)
    barcode = render_code39(text, narrow=4, wide=10, height=150, quiet=40)
    x0, y0 = 1400 - 90 - barcode.width, 420
    draw.text((x0 + barcode.width // 2, y0 + 165), f"PZN{text}", font=pil_font(26), fill=ink, anchor="ma")
    draw.text((72, 720), DEMO_LABEL + " · fiktive PZN mit gültiger Prüfziffer", font=pil_font(18), fill=(110, 110, 110))
    image_demo_marks(image, 1.2)
    image.paste(barcode.convert("RGB"), (x0, y0))
    golden = {
        "title": "Arzneimittelpackung (OTC) mit Code 39",
        "person": OTC_PERSON,
        "documentKind": "photo",
        "documentDate": None,
        "provider": None,
        "strategy": "barcode",
        "barcodes": [
            {
                "symbology": "code39",
                "format": "pzn",
                "payload": text,
                "pzn": PZN_IBUPROFEN_OTC,
                "geometry": {"x": x0, "y": y0, "width": barcode.width, "height": barcode.height},
            }
        ],
        "targets": [
            {
                "id": "package",
                "module": "pharmacy",
                "captureKinds": ["pharmacy.package_photo"],
                "fields": {
                    "name": "Ibuprofen DEMO 400 mg",
                    "pzn": PZN_IBUPROFEN_OTC,
                    "batch": OTC_BATCH,
                    "expiry": "2028-03",
                    "quantity": "20 Filmtabletten",
                },
                "fieldMatch": {"name": "fuzzy", "quantity": "fuzzy"},
                "itemKey": [],
                "items": [],
            }
        ],
    }
    return png_bytes(image), golden
