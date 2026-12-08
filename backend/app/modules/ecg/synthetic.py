"""Synthetic ECG material for tests and the demo - technical test signals, never a real recording.

* :func:`synthetic_ecg` - a sum-of-Gaussians waveform (P, Q, R, S, T) with known R-peak times.
* :func:`strip_image` - the waveform printed on pink 1 mm / 5 mm grid paper (optional calibration pulse,
  "handwriting", noise and shading) like a phone photo of a printout.
* :func:`vector_pdf` - the same strip as a PDF with vector paths (device-generated ECG PDFs).
* :func:`apple_health_csv` - an Apple Health ECG export (German or English header).
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# (amplitude mV, offset to the R peak in s, width sigma in s)
WAVES = (
    (0.12, -0.18, 0.022),  # P
    (-0.12, -0.028, 0.008),  # Q
    (1.10, 0.0, 0.0095),  # R
    (-0.28, 0.026, 0.009),  # S
    (0.32, 0.26, 0.045),  # T
)
PAPER = (251, 246, 242)
GRID_MINOR = (246, 196, 204)
GRID_MAJOR = (226, 122, 142)
INK = (28, 26, 30)


@dataclass
class SyntheticEcg:
    fs: float
    values: np.ndarray  # mV
    r_peaks_ms: np.ndarray
    rr_ms: np.ndarray = field(default_factory=lambda: np.zeros(0))

    @property
    def time_ms(self) -> np.ndarray:
        return np.arange(self.values.size) * 1000.0 / self.fs


def synthetic_ecg(
    duration_s: float = 10.0,
    fs: float = 500.0,
    hr_bpm: float = 72.0,
    *,
    hrv_ms: float = 0.0,
    amplitude: float = 1.0,
    first_ms: float | None = None,
    noise_mv: float = 0.0,
    seed: int = 0,
) -> SyntheticEcg:
    """Waveform with RR = 60000/hr (optionally modulated by ``hrv_ms`` with an 8-beat sine)."""
    n = round(duration_s * fs)
    t = np.arange(n) * 1000.0 / fs
    rr = 60000.0 / hr_bpm
    peaks: list[float] = []
    current = first_ms if first_ms is not None else 0.45 * rr
    k = 0
    while current < duration_s * 1000.0 - 350.0:
        peaks.append(current)
        current += rr + hrv_ms * math.sin(2 * math.pi * k / 8)
        k += 1
    values = np.zeros(n)
    for peak in peaks:
        for amp, offset, sigma in WAVES:
            centre = peak + offset * 1000.0
            lo, hi = np.searchsorted(t, [centre - 6 * sigma * 1000, centre + 6 * sigma * 1000])
            values[lo:hi] += amplitude * amp * np.exp(-0.5 * ((t[lo:hi] - centre) / (sigma * 1000.0)) ** 2)
    if noise_mv:
        values += np.random.default_rng(seed).normal(0, noise_mv, n)
    peaks_arr = np.array(peaks)
    return SyntheticEcg(fs=fs, values=values, r_peaks_ms=peaks_arr, rr_ms=np.diff(peaks_arr))


@dataclass
class StripLayout:
    px_per_mm: float
    speed: float  # mm/s
    gain: float  # mm/mV
    origin_x: float  # px of time 0 of the waveform
    baselines: list[float]  # px (y) of each band's isoelectric line
    band_mm: float
    calibration: bool


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except (OSError, TypeError):  # pragma: no cover - very old Pillow without FreeType
        return ImageFont.load_default()


def strip_image(
    leads: list[np.ndarray],
    fs: float,
    *,
    px_per_mm: float = 11.811,
    speed: float = 25.0,
    gain: float = 10.0,
    band_mm: float = 30.0,
    margin_mm: float = 6.0,
    calibration: bool = True,
    handwriting: bool = True,
    noise: float = 0.0,
    shading: float = 0.0,
    ink_width: int = 2,
    seed: int = 0,
) -> tuple[Image.Image, StripLayout]:
    """Print the leads (stacked bands, simultaneous) on ECG paper; returns the image and the exact layout."""
    duration_s = max(v.size for v in leads) / fs
    cal_mm = 8.0 if calibration else 0.0
    width_mm = margin_mm * 2 + cal_mm + duration_s * speed
    height_mm = margin_mm * 2 + band_mm * len(leads)
    width, height = round(width_mm * px_per_mm), round(height_mm * px_per_mm)
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    for k in range(int(width_mm) + 1):
        x = round(k * px_per_mm)
        major = k % 5 == 0
        draw.line([(x, 0), (x, height)], fill=GRID_MAJOR if major else GRID_MINOR, width=2 if major else 1)
    for k in range(int(height_mm) + 1):
        y = round(k * px_per_mm)
        major = k % 5 == 0
        draw.line([(0, y), (width, y)], fill=GRID_MAJOR if major else GRID_MINOR, width=2 if major else 1)
    origin_x = (margin_mm + cal_mm) * px_per_mm
    baselines = []
    for index, values in enumerate(leads):
        base = (margin_mm + band_mm * (index + 0.6)) * px_per_mm
        baselines.append(base)
        points = [
            (origin_x + (i / fs) * speed * px_per_mm, base - float(v) * gain * px_per_mm) for i, v in enumerate(values)
        ]
        if calibration:
            x0 = margin_mm * px_per_mm
            top = base - gain * px_per_mm  # 1 mV
            pulse = [
                (x0, base),
                (x0 + 1.5 * px_per_mm, base),
                (x0 + 1.5 * px_per_mm, top),
                (x0 + 6.5 * px_per_mm, top),
                (x0 + 6.5 * px_per_mm, base),
                (origin_x, base),
            ]
            draw.line(pulse, fill=INK, width=ink_width, joint="curve")
        draw.line(points, fill=INK, width=ink_width, joint="curve")
    if handwriting:
        # thin pen strokes in the top band margin: a time stamp and a loop, not connected to the trace
        draw.text(
            ((margin_mm + cal_mm + 30) * px_per_mm, (margin_mm + 0.6) * px_per_mm),
            "14:32 HF?",
            fill=(40, 48, 120),
            font=_font(int(4 * px_per_mm)),
        )
        loop = [
            (
                (margin_mm + cal_mm + 120 + 6 * math.cos(a)) * px_per_mm,
                (margin_mm + 3.5 + 2.5 * math.sin(a)) * px_per_mm,
            )
            for a in np.linspace(0, 2 * math.pi, 40)
        ]
        draw.line(loop, fill=(40, 48, 120), width=1)
    if noise or shading:
        rng = np.random.default_rng(seed)
        arr = np.asarray(image).astype(float)
        if shading:
            ramp = np.linspace(1.0, 1.0 - shading, width)[None, :, None]
            arr = arr * ramp
        if noise:
            arr = arr + rng.normal(0, noise, arr.shape)
        image = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    layout = StripLayout(
        px_per_mm=px_per_mm,
        speed=speed,
        gain=gain,
        origin_x=origin_x,
        baselines=baselines,
        band_mm=band_mm,
        calibration=calibration,
    )
    return image, layout


def png_bytes(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def vector_pdf(
    leads: list[np.ndarray],
    fs: float,
    *,
    speed: float = 25.0,
    gain: float = 10.0,
    band_mm: float = 30.0,
    margin_mm: float = 10.0,
    grid: bool = True,
    calibration: bool = True,
) -> tuple[bytes, float]:
    """A PDF page with a pink vector grid and one polyline per lead (reportlab). Returns ``(pdf, origin_x_mm)``."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    duration_s = max(v.size for v in leads) / fs
    cal_mm = 8.0 if calibration else 0.0
    width_mm = margin_mm * 2 + cal_mm + duration_s * speed
    height_mm = margin_mm * 2 + band_mm * len(leads)
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(width_mm * mm, height_mm * mm))
    pdf.setTitle("Synthetisches EKG (Testsignal)")
    if grid:
        for k in range(int(width_mm) + 1):
            major = k % 5 == 0
            pdf.setStrokeColorRGB(*(c / 255 for c in (GRID_MAJOR if major else GRID_MINOR)))
            pdf.setLineWidth(0.6 if major else 0.25)
            pdf.line(k * mm, 0, k * mm, height_mm * mm)
        for k in range(int(height_mm) + 1):
            major = k % 5 == 0
            pdf.setStrokeColorRGB(*(c / 255 for c in (GRID_MAJOR if major else GRID_MINOR)))
            pdf.setLineWidth(0.6 if major else 0.25)
            pdf.line(0, k * mm, width_mm * mm, k * mm)
    pdf.setStrokeColorRGB(0.1, 0.1, 0.12)
    pdf.setLineWidth(0.7)
    origin = margin_mm + cal_mm
    for index, values in enumerate(leads):
        base = height_mm - (margin_mm + band_mm * (index + 0.6))  # reportlab: y upwards
        path = pdf.beginPath()
        if calibration:
            x0 = margin_mm
            path.moveTo(x0 * mm, base * mm)
            path.lineTo((x0 + 1.5) * mm, base * mm)
            path.lineTo((x0 + 1.5) * mm, (base + gain) * mm)
            path.lineTo((x0 + 6.5) * mm, (base + gain) * mm)
            path.lineTo((x0 + 6.5) * mm, base * mm)
            path.lineTo(origin * mm, base * mm)
        else:
            path.moveTo(origin * mm, (base + float(values[0]) * gain) * mm)
        for i, v in enumerate(values):
            path.lineTo((origin + i / fs * speed) * mm, (base + float(v) * gain) * mm)
        pdf.drawPath(path, stroke=1, fill=0)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue(), origin


def apple_health_csv(values_mv: np.ndarray, *, lang: str = "de", fs: int = 512, decimal_comma: bool = False) -> str:
    """An Apple Health ECG export with a fictional header (voltages in µV, one value per line)."""
    if lang == "de":
        header = [
            "Name,Demo Beispielperson",
            "Geburtsdatum,01.01.1980",
            "Aufzeichnungsdatum,2026-03-12 08:15:00 +0100",
            "Klassifizierung,Beispielklassifizierung",
            "Symptome,Keine angegeben",
            "Software-Version,2",
            'Gerät,"Watch7,1"',
            f"Abtastrate,{fs} Hertz",
            "Ableitung,Ableitung I",
            "Einheit,µV",
        ]
    else:
        header = [
            "Name,Demo Example",
            "Date of Birth,1980-01-01",
            "Recorded Date,2026-03-12 08:15:00 +0100",
            "Classification,Example classification",
            "Symptoms,None",
            "Software Version,2",
            'Device,"Watch7,1"',
            f"Sample Rate,{fs} hertz",
            "Lead,Lead I",
            "Unit,µV",
        ]
    lines = []
    for value in values_mv:
        text = f"{float(value) * 1000:.3f}"
        lines.append(f'"{text.replace(".", ",")}"' if decimal_comma else text)
    return "\n".join([*header, "", *lines]) + "\n"
