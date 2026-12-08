"""Plot a trace window on ECG paper (PNG): 25 mm/s, 10 mm/mV, pink 1 mm / 5 mm grid.

Used for the AI package ("KI-Auswahl") and for thumbnails. Reconstructed traces carry the label
"rekonstruiert aus Scan – nicht diagnostisch" in the image itself, so the label travels with the picture.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PAPER = (252, 248, 244)
MINOR = (246, 200, 207)
MAJOR = (226, 128, 146)
INK = (20, 20, 24)
BEAT = (31, 111, 178)
SPEED = 25.0  # mm/s
GAIN = 10.0  # mm/mV
MAX_SIDE = 1600


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except (OSError, TypeError):  # pragma: no cover
        return ImageFont.load_default()


def plot_window(
    time_ms: np.ndarray,
    leads: dict[str, np.ndarray],
    from_ms: float,
    to_ms: float,
    *,
    beats_ms: list[float] | None = None,
    caption: str = "",
    max_side: int = MAX_SIDE,
) -> Image.Image:
    """Leads stacked (one band each), time window ``[from_ms, to_ms]``, optional beat markers (first lead)."""
    span_mm = max(1.0, (to_ms - from_ms) / 1000.0 * SPEED)
    bands: list[tuple[str, np.ndarray, float, float]] = []
    in_window = (time_ms >= from_ms) & (time_ms <= to_ms)
    for name, values in leads.items():
        part = values[in_window]
        finite = part[np.isfinite(part)]
        hi = float(finite.max()) if finite.size else 0.5
        lo = float(finite.min()) if finite.size else -0.5
        top_mv, bottom_mv = max(hi, 0.5) + 0.25, min(lo, -0.5) - 0.25
        bands.append((name, part, top_mv, bottom_mv))
    height_mm = sum((top - bottom) * GAIN for _, _, top, bottom in bands) + (8 if caption else 2)
    ppm = float(np.clip(min(8.0, max_side / span_mm, max_side / max(height_mm, 1)), 2.0, 8.0))
    width, height = round(span_mm * ppm) + 1, round(height_mm * ppm) + 1
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    for k in range(int(span_mm) + 1):
        x = round(k * ppm)
        draw.line([(x, 0), (x, height)], fill=MAJOR if k % 5 == 0 else MINOR, width=1)
    for k in range(int(height_mm) + 1):
        y = round(k * ppm)
        draw.line([(0, y), (width, y)], fill=MAJOR if k % 5 == 0 else MINOR, width=1)
    font = _font(max(10, int(3 * ppm)))
    times = time_ms[in_window]
    y_offset = 0.0
    for index, (name, part, top_mv, bottom_mv) in enumerate(bands):
        base = y_offset + top_mv * GAIN * ppm
        xs = (times - from_ms) / 1000.0 * SPEED * ppm
        ys = base - part * GAIN * ppm
        segment: list[tuple[float, float]] = []
        for x, y in zip(xs.tolist(), ys.tolist(), strict=True):
            if np.isfinite(y):
                segment.append((x, y))
            elif segment:
                if len(segment) > 1:
                    draw.line(segment, fill=INK, width=2)
                segment = []
        if len(segment) > 1:
            draw.line(segment, fill=INK, width=2)
        if index == 0 and beats_ms:
            for beat in beats_ms:
                if from_ms <= beat <= to_ms:
                    bx = (beat - from_ms) / 1000.0 * SPEED * ppm
                    draw.polygon([(bx - 4, y_offset + 2), (bx + 4, y_offset + 2), (bx, y_offset + 9)], fill=BEAT)
        draw.text((4, y_offset + 2), name, fill=INK, font=font)
        y_offset += (top_mv - bottom_mv) * GAIN * ppm
    if caption:
        draw.rectangle((0, height - 7 * ppm, width, height), fill=PAPER)
        draw.text((4, height - 6 * ppm), caption, fill=INK, font=font)
    return image


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
